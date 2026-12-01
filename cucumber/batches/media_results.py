"""Contamination by recipe version (U3.4b design §4.3, AC14–AC18). No writes.

Here, not in `media`, so `media` imports no events or batches (F15, Q6).

A batch is counted once, against the version in use on the Bangkok date of its
medium entry (F3, Q5). Its split children add to it; quarantine batches don't
(F4). Contamination = units thrown away + units quarantined, out of every unit
put on (F5). Counted per count unit (D-22); a figure shows from `MIN_BATCHES`.

G2 stubs: built at G3.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

MIN_BATCHES = 5  # AC15, spec Q8
SPLIT_DEPTH_MAX = 10  # split chains followed this far down (review)


@dataclass(frozen=True)
class BatchCounted:
    """One medium-root batch (F3, F4)."""

    batch_id: int
    shown_id: str
    entered_on: date
    stage: str | None
    count_unit: str
    put_on: int
    contaminated: int
    is_open: bool  # the root, or a split child it adds up, is open (F6)
    version_no: int | None  # None: before version 1 (F7)


@dataclass(frozen=True)
class Figure:
    """One cell of the results table."""

    version_no: int | None
    count_unit: str
    batches: int
    still_open: int
    put_on: int
    contaminated: int
    percent: Decimal | None  # None below MIN_BATCHES (AC15)


def batches_counted(media_code: str, stage: str | None) -> tuple[BatchCounted, ...]:
    """Every medium-root batch of `media_code`, oldest entry first; `stage`
    keeps only those put on at that stage (F8)."""
    raise NotImplementedError("U3.4b G3")


def figures(counted: Iterable[BatchCounted]) -> tuple[Figure, ...]:
    """One figure per version and count unit: newest version first, "before
    version 1" last, count units by key. Pure."""
    raise NotImplementedError("U3.4b G3")
