"""What can be sold, worked out from batches: the one place the rule lives
(U5.2, D-34; design §4.2).

Reads only. Nothing is stored or cached, so the next answer already reflects
the last event (AC6). `sellable` takes no user and returns the number only
(spec Q3 a); `sellable_detail` checks `view_plants` and returns the three
conditions and the batches behind the number (AC9).
"""

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

from django.contrib.auth.models import User

from cucumber.references.fixed import SALEABLE_STAGE, CountUnit

G3 = "U5.2 G3"


@dataclass(frozen=True)
class SellingUnit:
    """What one sold item holds: `per_unit` units of `count_unit`, from
    `first_stage` on. `ValueError` for `per_unit < 1` or an unknown unit."""

    count_unit: CountUnit
    per_unit: int
    first_stage: str


SINGLE = SellingUnit(CountUnit.PLANT, 1, SALEABLE_STAGE)


class Why(StrEnum):
    """Why a plant is not available, in the order they are checked (F7)."""

    NOT_PORTFOLIO = "not_portfolio"
    NO_STOCK = "no_stock"
    BELOW_MINIMUM = "below_minimum"


@dataclass(frozen=True)
class Sellable:
    """What any caller may see (spec Q3 a)."""

    plant_id: int
    selling_unit: SellingUnit
    units_available: int


@dataclass(frozen=True)
class CountedBatch:
    """One batch behind the number."""

    batch_id: int
    plant_seq: int  # the Bnnn
    location_id: str
    stage_id: str
    live_count: int


@dataclass(frozen=True)
class SellableDetail:
    """Staff: the three conditions and the batches (AC9)."""

    sellable: Sellable
    why: Why | None  # None = available
    is_portfolio: bool
    units: int  # base units, before dividing by per_unit
    minimum: int
    batches: tuple[CountedBatch, ...]


def decide(is_portfolio: bool, units: int, minimum: int, counted: int) -> Why | None:
    """The rule (AC1): `None` when all three hold, else the first reason."""
    raise NotImplementedError(G3)


def sellable(
    plant_ids: Iterable[int], unit: SellingUnit = SINGLE
) -> dict[int, Sellable]:
    """Units available per plant, for any caller. Three queries."""
    raise NotImplementedError(G3)


def sellable_detail(
    by_user: User, plant_ids: Iterable[int], unit: SellingUnit = SINGLE
) -> dict[int, SellableDetail]:
    """The same answer with its conditions and batches, for staff. Four queries."""
    raise NotImplementedError(G3)
