"""U1.4b F1: `first_below_zero` names the first event the total is below zero at.

The same walk as `goes_below_zero` (so every caller of that one is covered by
its own tests); this one says which entry, so a refusal can name it (AC14).
Red until G3: it is a stub.
"""

from datetime import UTC, datetime, timedelta
from typing import Any

from cucumber.events.projection import Effective, first_below_zero, goes_below_zero

START = datetime(2026, 11, 1, 9, 0, tzinfo=UTC)


def event(id_: int, action: str, day: int, **values: Any) -> Effective:
    return Effective(id_, action, START + timedelta(days=day), **values)


def test_none_when_the_total_never_goes_below_zero() -> None:
    events = [event(1, "intake", 0, qty_in=10), event(2, "out", 1, qty_out=10)]

    assert first_below_zero(events) is None
    assert not goes_below_zero(events)


def test_the_first_of_two_entries_that_break_it() -> None:
    events = [
        event(1, "intake", 0, qty_in=5),
        event(2, "out", 1, qty_out=6),
        event(3, "out", 2, qty_out=1),
    ]

    found = first_below_zero(events)

    assert found is not None
    assert found.id == 2


def test_a_count_sets_the_total_afresh_so_the_entry_after_it_is_named() -> None:
    events = [
        event(1, "intake", 0, qty_in=5),
        event(2, "count", 1, counted_qty=2),
        event(3, "out", 2, qty_out=3),
    ]

    found = first_below_zero(events)

    assert found is not None
    assert found.id == 3


def test_events_are_walked_in_dated_order_not_id_order() -> None:
    events = [
        event(2, "out", 0, qty_out=1),
        event(1, "intake", 1, qty_in=5),
    ]

    found = first_below_zero(events)

    assert found is not None
    assert found.id == 2
