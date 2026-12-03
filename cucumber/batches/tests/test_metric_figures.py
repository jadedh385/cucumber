"""U5.1a AC2, AC4–AC6, design F9, §4: the lines of each table, from counted
batches. Pure: no database.

Red until G3: `cells` and `percent` are stubs.
"""

from datetime import date
from decimal import Decimal

import pytest

from cucumber.batches.media_results import BatchCounted, percent
from cucumber.batches.metrics import By, Cell, MetricBatch, cells

DAY = date(2026, 11, 23)  # a Monday, 2026-W48


def one(
    batch_id: int = 1,
    *,
    day: date = DAY,
    unit: str = "vessel",
    put_on: int = 20,
    contaminated: int = 1,
    is_open: bool = False,
    plant: tuple[int, str] = (1, "PHL001 · Alpha"),
    medium: str = "M001",
    staff: int = 7,
    made: int = 0,
) -> MetricBatch:
    counted = BatchCounted(
        batch_id=batch_id,
        shown_id=f"PHL001 · B{batch_id:03}",
        entered_on=day,
        stage="P2",
        count_unit=unit,
        put_on=put_on,
        contaminated=contaminated,
        is_open=is_open,
        version_no=None,
    )
    return MetricBatch(counted, plant[0], plant[1], medium, staff, False, made)


def several(number: int, **values: object) -> list[MetricBatch]:
    return [one(index, **values) for index in range(1, number + 1)]  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("contaminated", "put_on", "batches", "expected"),
    [
        (5, 100, 5, "5.0"),
        (1, 16, 5, "6.3"),  # half up
        (0, 50, 5, "0.0"),
        (5, 100, 4, None),  # AC6
        (0, 0, 5, None),
    ],
)
def test_ac6_percent(
    contaminated: int, put_on: int, batches: int, expected: str | None
) -> None:
    found = percent(contaminated, put_on, batches)

    assert found == (None if expected is None else Decimal(expected))


@pytest.mark.parametrize(
    ("by", "key"),
    [
        (By.PLANT, "1"),
        (By.MEDIUM, "M001"),
        (By.WEEK, "2026-W48"),
        (By.STAFF, "7"),
    ],
)
def test_ac1_one_line_adds_its_batches_up(by: By, key: str) -> None:
    [line] = cells(several(5, is_open=True), by)

    assert line == Cell(key, "vessel", 5, 5, 100, 5, Decimal("5.0"), 0)


def test_ac4_output_adds_the_units_made_by_week() -> None:
    [line] = cells(several(5, unit="plant", made=11), By.OUTPUT)

    assert (line.key, line.made, line.batches) == ("2026-W48", 55, 5)


def test_ac4_two_weeks_stay_apart_newest_first() -> None:
    found = cells([one(1, made=3), one(2, day=date(2026, 11, 30), made=4)], By.OUTPUT)

    assert [(line.key, line.made) for line in found] == [
        ("2026-W49", 4),
        ("2026-W48", 3),
    ]


def test_ac2_the_iso_week_at_the_year_s_edge() -> None:
    found = cells([one(1, day=date(2027, 1, 3)), one(2, day=date(2027, 1, 4))], By.WEEK)

    assert [line.key for line in found] == ["2027-W01", "2026-W53"]


@pytest.mark.parametrize("by", list(By))
def test_ac5_count_units_are_never_added_together(by: By) -> None:
    found = cells(
        [*several(5, unit="vessel", made=1), *several(5, unit="plant", made=1)], by
    )

    assert [(line.count_unit, line.batches) for line in found] == [
        ("plant", 5),
        ("vessel", 5),
    ]


def test_ac6_four_batches_give_no_percentage() -> None:
    [line] = cells(several(4), By.PLANT)

    assert (line.batches, line.percent) == (4, None)


def test_f9_plants_by_label_never_by_percentage() -> None:
    found = cells(
        [
            one(1, plant=(1, "PHL002 · Beta"), contaminated=0),
            one(2, plant=(2, "PHL001 · Alpha"), contaminated=20),
        ],
        By.PLANT,
    )

    assert [line.key for line in found] == ["2", "1"]


def test_f9_media_by_code() -> None:
    found = cells([one(1, medium="M003"), one(2, medium="M001")], By.MEDIUM)

    assert [line.key for line in found] == ["M001", "M003"]


@pytest.mark.parametrize("by", list(By))
def test_no_batches_no_lines(by: By) -> None:
    assert cells([], by) == ()
