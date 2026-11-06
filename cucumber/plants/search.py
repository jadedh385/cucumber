"""Finding plants: the search box and likely duplicates (U1.1 design §3, §7).

Reads only. Both measures are pg_trgm's `word_similarity`, cut at
`CLOSE_MATCH`, written as `>=` on the function, never the session setting.
"""

from dataclasses import dataclass, field

from cucumber.plants.models import Plant

CLOSE_MATCH = 0.6  # measured on the 108 V.2 names (design §7)
MOST_CLOSE_MATCHES = 20
MOST_DUPLICATES = 10
LONGEST_SEARCH = 200  # characters of `q` kept (review F3)
WORDS_TRIED_AS_IDS = 3  # review F3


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
    hits: list[Hit] = field(default_factory=list)


def search_plants(text: str) -> Results:
    raise NotImplementedError("U1.1 G3")


def likely_duplicates(genus_code: str, name: str) -> list[Plant]:
    raise NotImplementedError("U1.1 G3")
