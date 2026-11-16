"""U1.7 AC6, AC9, design §4.3: the count sheet's check step.

`preview_counts` runs the real `write_count_sheet` and rolls it back, so the
check step can't disagree with the save: the same numbers, the same refusal.

Contracts fixed here: `preview_counts(recorded_by, write)` returns one
`CountLine` per typed batch in ascending id order; `before` is the total at
the sheet's date, `difference` is `counted - before`, `live_after` the
batch's number once saved.

Red until G3: `preview_counts` and `write_count_sheet` are stubs.
"""

import uuid
from collections.abc import Callable
from typing import Any

import pytest
from django.contrib.auth.models import User

from cucumber.batches.services import START_QTY_MAX
from cucumber.batches.tests.conftest import started
from cucumber.core.refusals import Refused
from cucumber.core.tests.stock import days_ago, live_count, log
from cucumber.events.counts import (
    MAX_SHEET_ROWS,
    CountSheet,
    count_sheet,
    write_count_sheet,
)
from cucumber.events.models import Event
from cucumber.events.previews import CountLine, preview_counts
from cucumber.events.services import close
from cucumber.events.tests.test_subculture_services import everything
from cucumber.plants.tests.conftest import plant_in

pytestmark = pytest.mark.django_db


def preview(by: User, counts: dict[int, int], **values: Any) -> list[CountLine]:
    sheet = CountSheet(counts, **values)
    return preview_counts(by, lambda: write_count_sheet(uuid.uuid4(), by, sheet))


@pytest.fixture
def collection(user: int) -> int:
    return plant_in("collection", user, sku="PHL007")


@pytest.fixture
def lab(tech: User, collection: int) -> int:
    """24 vessels, Lab at P2."""
    return started(tech, collection, qty=24)


@pytest.fixture
def nursery(tech: User, collection: int, lab: int) -> int:
    """40 vessels, Nursery at A1."""
    return started(tech, collection, location_code="nursery", stage_code="A1", qty=40)


def test_ac6_the_check_lists_only_typed_rows_with_their_differences(
    tech: User, lab: int, nursery: int
) -> None:
    lines = preview(tech, {lab: 20})

    [line] = lines
    assert line.batch.pk == lab
    assert (line.counted, line.before, line.difference) == (20, 24, -4)
    assert line.live_after == 20


def test_ac6_the_check_writes_nothing(tech: User, lab: int, nursery: int) -> None:
    before = everything()

    lines = preview(tech, {lab: 20, nursery: 40})

    assert [line.difference for line in lines] == [-4, 0]
    assert everything() == before
    assert not Event.objects.filter(action="count").exists()


def test_ac9_the_check_reads_a_changed_number_fresh(tech: User, lab: int) -> None:
    log(tech, lab, "out", qty_out=4, reason_code="out_given_away")

    [line] = preview(tech, {lab: 18})

    assert (line.before, line.difference) == (20, -2)


def test_s5_3_a_backdated_line_shows_the_number_then_and_now(
    tech: User, collection: int
) -> None:
    batch = started(tech, collection, qty=20, occurred_at=days_ago(3, 9))
    log(tech, batch, "out", qty_out=5, occurred_at=days_ago(1, 9))

    [line] = preview(tech, {batch: 18}, occurred_at=days_ago(2, 12))

    assert (line.before, line.counted, line.difference) == (20, 18, -2)
    assert line.live_after == 13
    assert live_count(batch) == 15  # nothing written


# ------------------------------------- the check refuses what the save does
def closed(tech: User, batch: int) -> dict[str, Any]:
    """The batch counted to 0 and closed; a sheet that counts it."""
    log(tech, batch, "count", counted_qty=0)
    close(uuid.uuid4(), tech, batch)
    return {"counts": {batch: 1}}


def sheets(lab: int, tech: User) -> dict[str, tuple[Callable[[], dict[str, Any]], str]]:
    """Each refusal: what sets it up and the sheet that meets it."""
    return {
        "empty": (lambda: {"counts": {}}, "count_sheet_empty"),
        "too-long": (
            lambda: {"counts": dict.fromkeys(range(1, MAX_SHEET_ROWS + 2), 1)},
            "count_sheet_too_long",
        ),
        "unknown": (lambda: {"counts": {lab + 1000: 1}}, "batch_not_found"),
        "range": (lambda: {"counts": {lab: START_QTY_MAX + 1}}, "log_qty_range"),
        "closed": (lambda: closed(tech, lab), "batch_not_open"),
        "before-start": (
            lambda: {"counts": {lab: 1}, "occurred_at": days_ago(7, 12)},
            "count_before_start",
        ),
    }


CASES = ["empty", "too-long", "unknown", "range", "closed", "before-start"]


@pytest.mark.parametrize("case", CASES)
def test_preview_the_check_refuses_exactly_what_the_save_refuses(
    tech: User, lab: int, case: str
) -> None:
    setup, rule = sheets(lab, tech)[case]
    values = setup()
    sheet = CountSheet(values.pop("counts"), **values)
    before = everything()

    with pytest.raises(Refused) as checked:
        preview_counts(tech, lambda: write_count_sheet(uuid.uuid4(), tech, sheet))
    with pytest.raises(Refused) as saved:
        count_sheet(uuid.uuid4(), tech, sheet)

    assert checked.value.rule == saved.value.rule == rule
    assert checked.value.message == saved.value.message
    assert getattr(checked.value, "field", None) == getattr(saved.value, "field", None)
    assert everything() == before
