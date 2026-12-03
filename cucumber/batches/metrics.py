"""Contamination and output, worked out from events (U5.1a design §4.2). No
writes.

Stubs until G3: the contracts are in design §15.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum

from django.contrib.auth.models import User

from cucumber.batches.media_results import BatchCounted


@dataclass(frozen=True)
class Period:
    """Bangkok dates, both inclusive; None means no limit on that side."""

    first: date | None
    last: date | None


class By(StrEnum):
    """One per table."""

    PLANT = "plant"
    MEDIUM = "medium"
    WEEK = "week"
    STAFF = "staff"
    OUTPUT = "output"


@dataclass(frozen=True)
class MetricBatch:
    """One medium-root batch, with what the tables group it by."""

    counted: BatchCounted
    plant_pk: int
    plant_label: str
    media_code: str
    staff_id: int
    imported: bool
    made: int  # 0 unless a subculture child (F5)


@dataclass(frozen=True)
class Cell:
    """One line of a table."""

    key: str
    count_unit: str
    batches: int
    still_open: int
    put_on: int
    contaminated: int
    percent: Decimal | None
    made: int


def metric_batches(by_user: User, by: By, period: Period) -> tuple[MetricBatch, ...]:
    raise NotImplementedError("U5.1a G3")


def cells(batches: Iterable[MetricBatch], by: By) -> tuple[Cell, ...]:
    raise NotImplementedError("U5.1a G3")


def behind(
    by_user: User, by: By, period: Period, key: str, unit: str
) -> tuple[MetricBatch, ...]:
    raise NotImplementedError("U5.1a G3")


def may_see_staff(user: User) -> bool:
    raise NotImplementedError("U5.1a G3")
