"""What would be written, and every row's outcome (U1.10a design §4.2)."""

from dataclasses import dataclass, field
from datetime import date
from typing import Literal

from cucumber.v2import.export import Export, GenusRow

NOT_BUILT = "U1.10a G3"

Kind = Literal["imported", "merged", "already_imported", "rejected"]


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


@dataclass(frozen=True)
class Loaded:
    """What a database already holds from an earlier run (AC13)."""

    skus: frozenset[str] = frozenset()
    batches: dict[str, int] = field(default_factory=dict)  # key -> import's last qty
    collection_names: frozenset[tuple[str, str]] = frozenset()  # (genus, name key)


@dataclass(frozen=True)
class Plan:
    genera_to_add: tuple[GenusRow, ...]
    plants: tuple[PlannedPlant, ...]
    batches: tuple[PlannedBatch, ...]
    outcomes: dict[tuple[str, int], Outcome]  # (file, row) -> outcome

    @property
    def rejected(self) -> dict[tuple[str, int], Outcome]:
        return {k: o for k, o in self.outcomes.items() if o.kind == "rejected"}


def what_is_loaded() -> Loaded:
    """Read-only: V.2 SKUs in `skus`, Intake notes starting `V2 `, import counts."""
    raise NotImplementedError(NOT_BUILT)


def make_plan(export: Export, today: date, already: Loaded | None = None) -> Plan:
    """Pure Python over the rows, plus read-only lookups. Never writes."""
    raise NotImplementedError(NOT_BUILT)
