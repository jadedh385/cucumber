"""Finding plants: the search box and likely duplicates (U1.1 design §3, §7).

Reads only. Both measures are pg_trgm's `word_similarity`, cut at
`CLOSE_MATCH`, written as `>=` on the function, never the session setting.
"""

import unicodedata
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from typing import Any

from django.contrib.postgres.search import TrigramWordSimilarity
from django.db.models import (
    BooleanField,
    Case,
    F,
    Func,
    IntegerField,
    Q,
    QuerySet,
    TextField,
    Value,
    When,
)
from django.db.models.functions import Greatest, StrIndex

from cucumber.ids.formats import plant_id as plant_label
from cucumber.ids.lookup import Found, look_up
from cucumber.ids.reading import Kind
from cucumber.plants.models import Plant, PlantStatus, name_key_of
from cucumber.plants.names import genus_word_fix
from cucumber.references.models import Genus

CLOSE_MATCH = 0.6  # measured on the 108 V.2 names (design §7)
MOST_CLOSE_MATCHES = 20
MOST_DUPLICATES = 10
LONGEST_SEARCH = 200  # characters of `q` kept (review F3)
WORDS_TRIED_AS_IDS = 3  # review F3
MIN_GENUS_LETTERS = 3  # typed letters that start a genus name (I-1)
SPACE_LIKE = ("Zs", "Cc")
PLANT_ORDER = ("genus__name", "name_key", "id")
# The list with nothing typed (I-3), and the statuses that can be picked (I-2).
LISTED_STATUSES = (PlantStatus.COLLECTION, PlantStatus.PORTFOLIO)
MATCHED_SELLER = "Matched seller"  # the seller is free text in the note (I-4)


@dataclass(frozen=True)
class Hit:
    """One row of the results: the plant, why it matched when that isn't the
    name ("Matched former SKU PHL005", "Matched PLT-0042"), and whether it is
    a close match (AC1b)."""

    plant: Plant
    reason: str = ""
    close: bool = False


@dataclass(frozen=True)
class Results:
    """What `search_plants` found.

    `opens` is the plant an exact ID names (the page redirects to it);
    `former_sku` is set when that ID was a former SKU. `genus_code` is the
    genus a leading genus name narrowed the search to. `hits` are the rows:
    exact matches, then close ones.
    """

    opens: Plant | None = None
    former_sku: str | None = None
    genus_code: str | None = None
    hits: Sequence[Hit] = field(default_factory=list)


class Rows(Sequence[Hit]):
    """Hits read from the database a page at a time: `len` counts, a slice
    fetches only that slice, so a list of every plant is never built."""

    def __init__(self, plants: QuerySet[Plant]) -> None:
        self._plants = plants.order_by(*PLANT_ORDER)

    def __len__(self) -> int:
        return self._plants.count()

    def __iter__(self) -> Iterator[Hit]:
        return (_row(plant) for plant in self._plants)

    def __getitem__(self, index):  # type: ignore[no-untyped-def]
        if isinstance(index, slice):
            return [_row(plant) for plant in self._plants[index]]
        return _row(self._plants[index])

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Sequence) and list(self) == list(other)

    __hash__ = None  # type: ignore[assignment]


def _row(plant: Plant) -> Hit:
    """A paged row, marked when only its seller note matched (`by_seller`)."""
    return Hit(plant, MATCHED_SELLER if getattr(plant, "by_seller", False) else "")


def _sellers(plants: QuerySet[Plant], text: str) -> QuerySet[Plant]:
    """Plants whose seller note holds `text`, any case, runs of spaces as one."""
    # Not the models helper: a text column needs its output type named.
    note = Func(
        F("source_note"),
        Value(r"\s+"),
        Value(" "),
        Value("g"),
        function="regexp_replace",
        output_field=TextField(),
    )
    return plants.alias(note=note).filter(note__icontains=" ".join(text.split()))


def word_similarity(typed: Any, stored: Any) -> Func:
    """pg_trgm's `word_similarity(typed, stored)`; the stubs only know strings."""
    return TrigramWordSimilarity(typed, stored)


def _tidy(text: str) -> str:
    """NFC, every space-like or control character a plain space (PostgreSQL
    text can't hold NUL), cut to `LONGEST_SEARCH`."""
    folded = unicodedata.normalize("NFC", text)
    spaced = "".join(
        " " if unicodedata.category(char) in SPACE_LIKE else char for char in folded
    )
    return spaced[:LONGEST_SEARCH].strip()


def _visible() -> QuerySet[Plant]:
    return Plant.objects.exclude(status=PlantStatus.VOIDED).select_related("genus")


def _ordered(plants: QuerySet[Plant]) -> list[Plant]:
    return list(plants.order_by(*PLANT_ORDER))


def _leading_genus(text: str) -> tuple[Genus | None, str]:
    """The genus named in front of `text` (longest name first) and the rest."""
    genera = sorted(Genus.objects.all(), key=lambda g: -len(g.name.split()))
    for genus in genera:
        rest = genus_word_fix(genus.name, text)
        if rest is not None:
            return genus, rest
    return None, text


def _genera_started_by(word: str) -> list[Genus]:
    """Genera whose code is `word`, or whose name starts with it (I-1)."""
    low = word.lower()
    by_name = len(low) >= MIN_GENUS_LETTERS
    return [
        genus
        for genus in Genus.objects.all()
        if genus.code.lower() == low or (by_name and genus.name.lower().startswith(low))
    ]


def _found(text: str) -> Found | None:
    return look_up(text)


def _id_hit(found: Found, codes: set[str], status: PlantStatus | None) -> Hit | None:
    """The row for a plant an ID word names, or none (voided, filtered out)."""
    plant = found.record
    if not isinstance(plant, Plant) or plant.status == PlantStatus.VOIDED:
        return None
    if codes and plant.genus_id not in codes:
        return None
    if status is not None and plant.status != status:
        return None
    if found.former_sku:
        return Hit(plant, f"Matched former SKU {found.former_sku}")
    return Hit(plant, f"Matched {plant_label(plant.pk)}")


def _split_ids(
    text: str, codes: set[str], status: PlantStatus | None
) -> tuple[list[Hit], str]:
    """The plants that the first words name as IDs, and the text left over.

    A word is tried with the next word first (`PLT 0042`), then alone. An ID
    word of any kind is taken out of the name text; a batch or an event is
    not opened here, so it only goes (design §3 step 4, review F3).
    """
    words = text.split()
    hits: list[Hit] = []
    rest: list[str] = []
    i = 0
    while i < len(words):
        found, used = None, 1
        if i < WORDS_TRIED_AS_IDS:
            if i + 1 < len(words):
                found, used = _found(f"{words[i]} {words[i + 1]}"), 2
            if found is None:
                found, used = _found(words[i]), 1
        if found is None:
            rest.append(words[i])
        else:
            hit = _id_hit(found, codes, status)
            hits += [hit] if hit else []
        i += used
    return hits, " ".join(rest)


def search_plants(
    text: str, status: PlantStatus | None = None, may_open: bool = True
) -> Results:
    """`status` narrows the list and the search; an exact ID opens regardless.
    A search with no `status` covers every status but Voided, so nobody
    registers a plant that exists as Candidate or Retired (I-3). Plants whose
    seller note holds the text are listed too, marked (I-4). While typing
    (`may_open` false) an exact ID is a row, not a page to open."""
    tidy = _tidy(text)
    plants = _visible() if status is None else _visible().filter(status=status)
    if not tidy:
        listed_now = plants.filter(status__in=LISTED_STATUSES)
        return Results(hits=Rows(listed_now))
    found = _found(tidy)
    if may_open and found is not None and found.kind is Kind.PLANT:
        return Results(opens=found.record, former_sku=found.former_sku)  # type: ignore[arg-type]
    genera, rest = _leading_genera(tidy)
    codes = {genus.code for genus in genera}
    code = genera[0].code if len(genera) == 1 else None
    scope = plants.filter(genus__in=genera) if genera else plants
    if not rest:
        # A lone genus word lists the genus and plants named like the word,
        # paged from the database (Rows), so the name matches lose their flag.
        key = name_key_of(Value(tidy))
        exact = plants.annotate(at=StrIndex("name_key", key)).filter(at__gt=0)
        close = (
            plants.annotate(score=word_similarity(key, "name_key"))
            .filter(score__gte=CLOSE_MATCH)
            .order_by("-score", "id")[:MOST_CLOSE_MATCHES]
        )
        named = (
            Q(genus__in=genera)
            | Q(pk__in=exact.values("pk"))
            | Q(pk__in=close.values("pk"))
        )
        sellers = Q(pk__in=_sellers(plants, tidy).values("pk"))
        by_seller = Case(
            When(named, then=Value(False)),
            default=Value(True),
            output_field=BooleanField(),
        )
        rows = plants.filter(named | sellers).annotate(by_seller=by_seller)
        return Results(genus_code=code, hits=Rows(rows))
    hits = _name_hits(scope, rest, codes, status)
    if genera and not hits:  # nothing in the genus: the whole text is a name
        hits = _name_hits(plants, tidy, set(), status)
    return Results(genus_code=code, hits=_with_sellers(hits, plants, tidy))


def _with_sellers(hits: list[Hit], plants: QuerySet[Plant], text: str) -> list[Hit]:
    """`hits`, then the plants only their seller note matched, marked (I-4)."""
    listed = [hit.plant.pk for hit in hits]
    sellers = _sellers(plants, text).exclude(pk__in=listed)
    return [*hits, *(Hit(plant, MATCHED_SELLER) for plant in _ordered(sellers))]


def _leading_genera(text: str) -> tuple[list[Genus], str]:
    """The genus (or genera) the text starts with, and the rest: a full genus
    name, else a first word that is a code or the start of a name (I-1)."""
    genus, rest = _leading_genus(text)
    if genus:
        return [genus], rest
    first, _, rest = text.partition(" ")
    genera = _genera_started_by(first)
    return (genera, rest.strip()) if genera else ([], text)


def _name_hits(
    scope: QuerySet[Plant], rest: str, codes: set[str], status: PlantStatus | None
) -> list[Hit]:
    """Plants in `scope` named like `rest` (exact, then IDs, then close)."""
    id_hits, rest = _split_ids(rest, codes, status)
    hits: list[Hit] = []
    if rest:
        key = name_key_of(Value(rest))
        exact = scope.annotate(at=StrIndex("name_key", key)).filter(at__gt=0)
        hits = [Hit(plant) for plant in _ordered(exact)]
    listed = {hit.plant.pk for hit in hits}
    for hit in id_hits:
        if hit.plant.pk not in listed:
            listed.add(hit.plant.pk)
            hits.append(hit)
    if rest:
        close = (
            scope.exclude(pk__in=listed)
            .annotate(score=word_similarity(key, "name_key"))
            .filter(score__gte=CLOSE_MATCH)
            .order_by("-score", "genus__name", "name_key", "id")[:MOST_CLOSE_MATCHES]
        )
        hits += [Hit(plant, close=True) for plant in close]
    return hits


def likely_duplicates(genus_code: str, name: str) -> list[Plant]:
    """Names close to `name` in either direction, any genus, same genus first."""
    key = name_key_of(Value(name))
    score = Greatest(
        word_similarity(key, "name_key"),
        word_similarity(F("name_key"), key),
    )
    same_genus = Case(
        When(genus_id=genus_code, then=Value(0)),
        default=Value(1),
        output_field=IntegerField(),
    )
    return list(
        _visible()
        .annotate(score=score, other_genus=same_genus)
        .filter(score__gte=CLOSE_MATCH)
        .order_by("other_genus", F("score").desc(), "genus__name", "name_key", "id")[
            :MOST_DUPLICATES
        ]
    )
