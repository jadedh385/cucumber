"""What would be written, and every row's outcome (U1.10a design §4.2).

Pure Python over the read rows, plus read-only lookups. It never writes, so
the dry run can run it inside a read-only transaction (F7).
"""

import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from typing import Literal

from django.contrib.auth.models import User

from cucumber.batches.models import Batch
from cucumber.batches.services import Start, check_start, check_start_reads
from cucumber.core.audit import LONGEST_NOTE
from cucumber.core.refusals import Refused
from cucumber.events.models import Action, Event
from cucumber.events.writing import IMPORTED_NOTE_START
from cucumber.plants.models import Plant, PlantSource, PlantStatus, Sku
from cucumber.plants.names import QUOTE_MARKS
from cucumber.plants.services import LONGEST_NOTE as LONGEST_PLANT_NOTE
from cucumber.plants.services import GenusWordRefused, checked_name
from cucumber.references.fixed import SEED_STAGE, CountUnit
from cucumber.references.lists import ListName
from cucumber.references.models import Genus, Location
from cucumber.references.reading import check_active
from cucumber.v2import.export import (
    HOYA,
    INVENTORY,
    PLANTS,
    Export,
    GenusRow,
    InventoryRow,
    Mapping,
    label_of,
)

Kind = Literal["imported", "merged", "already_imported", "rejected"]

# The fixed decisions: rules, not data (design §4.1).
LOCATION = Location.LAB  # DG-7: every V.2 batch is in the Lab
PLANT_UNIT, PLANT_CONTAINER = CountUnit.PLANT, "flask_250ml"  # DG-8
SEED_UNIT, SEED_CONTAINER = CountUnit.SEED, "disposable_cup"  # DG-4, AC9
OWN_GROWN = PlantSource.PROPAGATED  # Q1 (DG-22)
BOUGHT = PlantSource.PURCHASE  # AC5
HOYA_SOURCE = PlantSource.UNKNOWN  # DG-13
KEY_PREFIX = IMPORTED_NOTE_START  # the Intake note's repeat key starts so (AC13)
# SKU/batches/stage; a Batch is letters and numbers (export.py), so the key ends
# at the first space or ";" whatever the staff column holds.
# A Collection plant keeps its V.2 SKU at the start of its notes (`_finish_plant`).
V2_SKU_NOTE = re.compile(r"V\.2 SKU ([A-Z]{3}[0-9]+)(?=;|$)")
REPEAT_KEY = re.compile(
    rf"{KEY_PREFIX}([A-Z]{{3}}[0-9]+/[A-Za-z0-9]+(?:\+[A-Za-z0-9]+)*/P[012])(?=[ ;]|$)"
)
NOTE_JOIN = "; "
# checked_name reads the person only to let them keep the genus word, which
# the import never does, so nobody's standing is read.
NOBODY = User()


@dataclass(frozen=True)
class Outcome:
    kind: Kind
    detail: str = ""  # merged: the row kept; rejected: the words; imported: the target


@dataclass(frozen=True)
class PlannedPlant:
    v2_sku: str
    genus_code: str
    name: str
    status: str  # "portfolio" | "collection"
    source: str
    notes: str
    renamed_from: str | None = None


@dataclass(frozen=True)
class Point:
    qty: int
    day: date | None
    row: int  # the Inventory `No.`


@dataclass(frozen=True)
class PlannedBatch:
    key: str  # "PGC002/001+002/P0": the repeat key (AC13)
    v2_sku: str
    stage: str
    unit: str  # "plant" | "seed"
    container: str
    media: str | None
    intake: Point
    count: Point | None
    close: bool  # the merged batch that ends at 0 (Q2)
    note: str
    v2_latest: int = 0  # the latest V.2 quantity, for the report (AC16)

    @property
    def final_qty(self) -> int:
        """What the import's own last event leaves: its Count, else its Intake."""
        return self.intake.qty if self.count is None else self.count.qty


@dataclass(frozen=True)
class Loaded:
    """What a database already holds from an earlier run (AC13)."""

    plants: dict[str, int] = field(default_factory=dict)  # V.2 SKU in skus -> plant
    batches: dict[str, int] = field(default_factory=dict)  # key -> import's last qty
    names: dict[tuple[str, str], int] = field(default_factory=dict)  # (genus, key)
    # Plants the import did not make (staff's, or app-issued SKUs): never matched,
    # and a V.2 plant that collides with one is refused (G4, design §17).
    foreign_names: frozenset[tuple[str, str]] = frozenset()
    foreign_skus: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Plan:
    genera_to_add: tuple[GenusRow, ...]
    plants: tuple[PlannedPlant, ...]
    batches: tuple[PlannedBatch, ...]
    outcomes: dict[tuple[str, int], Outcome]  # (file, row) -> outcome
    existing: dict[str, int] = field(default_factory=dict)  # V.2 SKU -> plant there

    @property
    def rejected(self) -> dict[tuple[str, int], Outcome]:
        return {k: o for k, o in self.outcomes.items() if o.kind == "rejected"}


class _Rejected(Exception):
    """One group's or plant's refusal, in words for the Owner."""

    def __init__(self, words: str) -> None:
        super().__init__(words)
        self.words = words


def name_key(name: str) -> str:
    """The plants' `name_key`, folded in Python as the column folds (Q6)."""
    return " ".join(QUOTE_MARKS.sub("", name).split()).lower()


# ------------------------------------------------------------- the database


def repeat_key(note: str) -> str | None:
    """The repeat key an Intake note starts with; None for any other note."""
    found = REPEAT_KEY.match(note)
    return None if found is None else found.group(1)


def what_is_loaded() -> Loaded:
    """Read-only, by keys the Admin cannot change in the app (design §4.3).

    An imported plant is one with an imported batch (a Portfolio plant, by its V.2
    SKU in `skus`) or with `V.2 SKU …` at the start of its notes (a Collection
    plant). Only those are matched, by SKU or by genus + name key; any other plant
    is `foreign_*`. A batch by its Intake note's repeat key, with the quantity of the
    import's own last event (its first Count in the import's own transaction,
    else the Intake), not `live_count`.
    """
    intakes = [
        (batch, key, qty_in, at)
        for batch, note, qty_in, at in Event.objects.filter(
            action=Action.INTAKE, note__startswith=KEY_PREFIX
        ).values_list("batch_id", "note", "qty_in", "recorded_at")
        if (key := repeat_key(note)) is not None
    ]
    imported_at = {batch: at for batch, _, _, at in intakes}
    first_counts: dict[int, int] = {}
    counts = Event.objects.filter(
        action=Action.COUNT, batch_id__in=list(imported_at)
    ).order_by("-id")
    for batch, at, qty in counts.values_list("batch_id", "recorded_at", "counted_qty"):
        if at == imported_at[batch]:  # the import's own, not a staff Count after
            first_counts[batch] = qty or 0  # newest first, so the oldest is kept
    batches = {
        key: first_counts.get(batch, qty_in) for batch, key, qty_in, _ in intakes
    }
    imported = set(
        Batch.objects.filter(pk__in=list(imported_at)).values_list(
            "plant_id", flat=True
        )
    )
    noted = {
        found.group(1): pk
        for pk, note in Plant.objects.filter(notes__startswith="V.2 SKU ").values_list(
            "id", "notes"
        )
        if (found := V2_SKU_NOTE.match(note))
    }
    imported |= set(noted.values())
    skus = list(Sku.objects.values_list("sku", "plant_id"))
    plants = {sku: pk for sku, pk in skus if pk in imported} | noted
    plant_names = [
        ((genus, name_key(name)), pk)
        for pk, genus, name in Plant.objects.exclude(
            status=PlantStatus.VOIDED
        ).values_list("id", "genus_id", "full_name")
    ]
    return Loaded(
        plants=plants,
        batches=batches,
        names={k: pk for k, pk in plant_names if pk in imported},
        foreign_names=frozenset(k for k, pk in plant_names if pk not in imported),
        foreign_skus=frozenset(sku for sku, pk in skus if pk not in imported),
    )


# ------------------------------------------------------------------ the plan


def make_plan(export: Export, today: date, already: Loaded | None = None) -> Plan:
    """Pure Python over the rows, plus read-only lookups. Never writes."""
    loaded = already or Loaded()
    outcomes: dict[tuple[str, int], Outcome] = {}
    in_db = {g.code: g for g in Genus.objects.all()}
    names = _plant_names(export, in_db, loaded, outcomes)
    existing = {sku: n.existing for sku, n in names.items() if n.existing is not None}
    batches, zero_notes = _plan_batches(export, set(names), today, loaded, outcomes)
    stocked = {b.v2_sku for b in batches} | {k.split("/")[0] for k in loaded.batches}
    plants = []
    for sku, named in names.items():
        plant = _finish_plant(named, sku in stocked, export.mapping, zero_notes[sku])
        if isinstance(plant, _Rejected):
            outcomes[(named.file, named.row)] = Outcome("rejected", plant.words)
        elif named.existing is None:
            plants.append(plant)
    needed = {p.genus_code for p in plants}
    genera = tuple(
        GenusRow(g.code, export.mapping.genus_names.get(g.code, g.name))
        for g in export.genera
        if g.code in needed and g.code not in in_db
    )
    return Plan(genera, tuple(plants), tuple(batches), outcomes, existing)


# -------------------------------------------------------------------- plants


@dataclass(frozen=True)
class _Named:
    file: str
    row: int
    sku: str
    genus_code: str
    name: str
    renamed_from: str | None
    notes: tuple[str, ...]
    is_hoya: bool
    existing: int | None


def _plant_names(
    export: Export,
    in_db: dict[str, Genus],
    loaded: Loaded,
    outcomes: dict[tuple[str, int], Outcome],
) -> dict[str, _Named]:
    """Each plant row named, merged (same name key) or rejected (AC3)."""
    rows = [
        (
            PLANTS,
            p.row,
            p.sku,
            p.cultivar,
            (f"Introduced {p.introduced}" if p.introduced else "", p.column_1),
        )
        for p in export.plants
    ] + [(HOYA, h.row, h.sku, h.name, ()) for h in export.hoya]
    named: dict[str, _Named] = {}
    holders: dict[tuple[str, str], str] = {}
    for file, row, sku, typed, notes in rows:
        code = sku[:3]
        where = f"{label_of(file)} row {row} ({sku})"
        try:
            genus = _genus_for(code, in_db, export)
            name, renamed_from = _name(genus, sku, typed, export.mapping)
        except _Rejected as rejected:
            outcomes[(file, row)] = Outcome("rejected", f"{where}: {rejected.words}")
            continue
        key = (code, name_key(name))
        if key in holders:
            outcomes[(file, row)] = Outcome("merged", f"same name as {holders[key]}")
            continue
        existing = loaded.plants.get(sku) or loaded.names.get(key)
        if existing is None and (
            key in loaded.foreign_names or sku in loaded.foreign_skus
        ):
            outcomes[(file, row)] = Outcome(
                "rejected", f"{where}: {_foreign(sku, name)}"
            )
            continue
        holders[key] = sku
        outcomes[(file, row)] = Outcome(
            "imported" if existing is None else "already_imported", name
        )
        kept = tuple(n for n in notes if n)
        named[sku] = _Named(
            file, row, sku, code, name, renamed_from, kept, file == HOYA, existing
        )
    return named


def _foreign(sku: str, name: str) -> str:
    return (
        f'Cucumber already has a plant named "{name}" or with the SKU {sku} that was'
        " not imported. The Owner decides."
    )


def _genus_for(code: str, in_db: dict[str, Genus], export: Export) -> Genus:
    """The genus as the app will name it; an inactive one is refused."""
    if code in in_db:
        try:
            check_active(ListName.GENERA, code)
        except Refused as refusal:
            raise _Rejected(f"genus {code}: {refusal.message}") from refusal
        return in_db[code]
    listed = {g.code: g.name for g in export.genera}
    return Genus(code=code, name=export.mapping.genus_names.get(code, listed[code]))


def _name(
    genus: Genus, sku: str, typed: str, mapping: Mapping
) -> tuple[str, str | None]:
    """The stored name, and what V.2 called it when the mapping renames it."""
    rename = mapping.renames.get(sku)
    text = typed if rename is None else rename
    try:
        name = checked_name(genus, text, NOBODY, keep_genus_word=False)
    except GenusWordRefused as refusal:
        if not refusal.fixed:
            words = "the name is the genus; add a rename in mapping.toml."
            raise _Rejected(words) from refusal
        name = refusal.fixed  # D-19: the genus word comes off the front
    except Refused as refusal:
        raise _Rejected(f"{refusal.message} Add a rename in mapping.toml.") from refusal
    return name, (None if rename is None else typed)


def _finish_plant(
    named: _Named, is_stocked: bool, mapping: Mapping, zero_notes: list[str]
) -> PlannedPlant | _Rejected:
    """Status, source and notes (AC4, AC5, AC6)."""
    if named.is_hoya:
        status, source = PlantStatus.COLLECTION, HOYA_SOURCE
    elif named.sku in mapping.bought:
        status, source = PlantStatus.COLLECTION, BOUGHT
    else:
        status = PlantStatus.PORTFOLIO if is_stocked else PlantStatus.COLLECTION
        source = OWN_GROWN
    kept_sku = () if status == PlantStatus.PORTFOLIO else (f"V.2 SKU {named.sku}",)
    notes = NOTE_JOIN.join((*kept_sku, *named.notes, *zero_notes))
    if len(notes) > LONGEST_PLANT_NOTE:
        return _Rejected(
            f"{named.sku}: the plant note is {len(notes)} characters"
            f" ({LONGEST_PLANT_NOTE} at most)."
        )
    return PlannedPlant(
        named.sku,
        named.genus_code,
        named.name,
        str(status),
        str(source),
        notes,
        named.renamed_from,
    )


# ------------------------------------------------------------------- batches


@dataclass(frozen=True)
class _Group:
    key: str
    sku: str
    label: str  # "PGC002 batch 001+002 P0", for the Owner's words
    stage: str
    parts: tuple[tuple[InventoryRow, ...], ...]  # each V.2 batch, sorted by day

    @property
    def rows(self) -> tuple[InventoryRow, ...]:
        return tuple(sorted((r for p in self.parts for r in p), key=_by_day))

    @property
    def is_merge(self) -> bool:
        return len(self.parts) > 1


def _by_day(row: InventoryRow) -> tuple[date, int]:
    return (row.updated_date, row.no)


def _groups(export: Export) -> list[_Group]:
    """One per SKU + batch + stage; the mapping's merges joined first (DG-21)."""
    by_key: dict[tuple[str, str, str], list[InventoryRow]] = defaultdict(list)
    for row in export.inventory:
        by_key[(row.sku, row.batch, row.stage)].append(row)
    parts = {k: tuple(sorted(rows, key=_by_day)) for k, rows in by_key.items()}
    groups = []
    for merge in export.mapping.merges:
        keys = [
            (merge.sku, b, merge.stage)
            for b in merge.batches
            if (merge.sku, b, merge.stage) in parts
        ]
        if keys:
            joined = "+".join(k[1] for k in keys)
            groups.append(
                _group(merge.sku, joined, merge.stage, [parts.pop(k) for k in keys])
            )
    groups += [_group(sku, b, stage, [rows]) for (sku, b, stage), rows in parts.items()]
    return groups


def _group(
    sku: str, batch: str, stage: str, parts: list[tuple[InventoryRow, ...]]
) -> _Group:
    return _Group(
        f"{sku}/{batch}/{stage}",
        sku,
        f"{sku} batch {batch} {stage}",
        stage,
        tuple(parts),
    )


def _plan_batches(
    export: Export,
    planted: set[str],
    today: date,
    loaded: Loaded,
    outcomes: dict[tuple[str, int], Outcome],
) -> tuple[list[PlannedBatch], dict[str, list[str]]]:
    """Each group's batch, and the plant-note lines of the groups that end at 0."""
    batches: list[PlannedBatch] = []
    zero_notes: dict[str, list[str]] = defaultdict(list)
    for group in _groups(export):
        rows = [(INVENTORY, r.no) for r in group.rows]
        try:
            batch = _plan_group(group, planted, export.mapping, today)
        except _Rejected as rejected:
            outcomes.update(dict.fromkeys(rows, Outcome("rejected", rejected.words)))
            continue
        if batch is None:
            last = group.rows[-1]
            zero_notes[group.sku].append(
                f"V.2 {group.key} ended at 0 on {last.updated_date}"
            )
            outcomes.update(dict.fromkeys(rows, Outcome("merged", "the plant note")))
            continue
        before = loaded.batches.get(group.key)
        if before is None:
            batches.append(batch)
            outcomes.update(dict.fromkeys(rows, Outcome("imported", group.key)))
        elif before == batch.final_qty:
            outcomes.update(dict.fromkeys(rows, Outcome("already_imported", group.key)))
        else:
            words = (
                f"{group.label}: Cucumber has {before}, the export says"
                f" {batch.final_qty}. Make a new export (freeze)."
            )
            outcomes.update(dict.fromkeys(rows, Outcome("rejected", words)))
    return batches, zero_notes


def _plan_group(
    group: _Group, planted: set[str], mapping: Mapping, today: date
) -> PlannedBatch | None:
    """The group's batch; None when it ends at 0 (AC7); `_Rejected` with words."""
    if group.sku not in planted:
        raise _Rejected(f"{group.label}: its plant's row is not loaded.")
    for row in group.rows:
        if row.updated_date > today:
            where = f"Inventory row {row.no}, Updated Date"
            raise _Rejected(f"{where}: {row.updated_date} is in the future.")
    latest = sum(part[-1].updated for part in group.parts)
    if latest == 0 and not group.is_merge:
        return None
    is_seed = group.sku[:3] in mapping.seed_genera
    intake, count = _points(group, latest, is_seed)
    first = group.rows[0]
    code = first.media or mapping.blank_media
    media = mapping.media_fixes.get(code, code) or None
    _check_start(group, is_seed, intake.qty, media)
    note = _note(group, is_seed)
    return PlannedBatch(
        key=group.key,
        v2_sku=group.sku,
        stage=SEED_STAGE if is_seed else group.stage,
        unit=SEED_UNIT if is_seed else PLANT_UNIT,
        container=SEED_CONTAINER if is_seed else PLANT_CONTAINER,
        media=media,
        intake=intake,
        count=count,
        close=count is not None and count.qty == 0,
        note=note,
        v2_latest=latest,
    )


def _points(group: _Group, latest: int, is_seed: bool) -> tuple[Point, Point | None]:
    """The Intake and the Count (AC8); a seed lot: one undated Intake (AC9)."""
    rows = group.rows
    if is_seed:
        return Point(latest, None, rows[-1].no), None
    firsts = [part[0] for part in group.parts]
    qty = sum(r.initial if r.initial > 0 else r.updated for r in firsts)
    if qty == 0:
        raise _Rejected(f"{group.label}: the first row has no quantity to start with.")
    intake = Point(qty, rows[0].updated_date, rows[0].no)
    if len(rows) == 1 and latest == qty:  # a row that grew: Intake, then Count
        return intake, None
    return intake, Point(latest, rows[-1].updated_date, rows[-1].no)


def _check_start(group: _Group, is_seed: bool, qty: int, media: str | None) -> None:
    """The Start rules that need no write (§4.2), in the house words."""
    start = Start(
        location_code=LOCATION,
        stage_code=SEED_STAGE if is_seed else group.stage,
        count_unit=SEED_UNIT if is_seed else PLANT_UNIT,
        container_type_code=SEED_CONTAINER if is_seed else PLANT_CONTAINER,
        qty=qty,
        media_code=media,
    )
    try:
        check_start(start)
        check_start_reads(start, None)
        if media is not None:
            check_active(ListName.MEDIA_CODES, media)
    except Refused as refusal:
        raise _Rejected(f"{group.label}: {refusal.message}") from refusal


def _note(group: _Group, is_seed: bool) -> str:
    """The repeat key, then the V.2 history the events don't carry (AC10, AC13)."""
    rows = group.rows
    staff = ", ".join(dict.fromkeys(r.staff for r in rows if r.staff))
    middle = rows if is_seed else rows[1:-1]
    former = ", ".join(dict.fromkeys(r.former_batch for r in rows if r.former_batch))
    first_media = rows[0].media
    other_media = ", ".join(
        dict.fromkeys(r.media for r in rows if r.media and r.media != first_media)
    )
    contamination = sum(r.contamination for r in rows)
    parts = [
        f"{KEY_PREFIX}{group.key} {staff}".strip(),
        "V.2 rows " + ", ".join(str(r.no) for r in rows),
        ("History " + ", ".join(f"{r.updated_date} {r.updated}" for r in middle))
        if middle
        else "",
        f"Contamination {contamination}" if contamination else "",
        f"Former batch {former}" if former else "",
        f"Also on {other_media}" if other_media else "",
        f"V.2 stage {group.stage}" if is_seed else "",
    ]
    note = NOTE_JOIN.join(p for p in parts if p)
    if len(note) > LONGEST_NOTE:
        raise _Rejected(
            f"{group.label}: the history note is {len(note)} characters"
            f" ({LONGEST_NOTE} at most)."
        )
    return note
