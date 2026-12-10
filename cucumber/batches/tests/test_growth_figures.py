"""U5.1b AC11, AC13, AC15, AC17, design F4, F5, F9–F12: the lines of each
table, from counted sessions, stays and lines. Pure: no database.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from cucumber.batches.growth import (
    LineCounted,
    LineEnd,
    SessionCounted,
    Stay,
    StayEnd,
    factor_cells,
    saleable_cells,
    stage_cells,
)

DAY = date(2026, 11, 23)
ALPHA, BETA = (1, "PHL001 · Alpha"), (2, "PHL002 · Beta")


def session(
    number: int = 1,
    used: int = 5,
    made: int = 55,
    cycle: int | None = 28,
    unit: str = "vessel",
    plant: tuple[int, str] = ALPHA,
) -> SessionCounted:
    return SessionCounted(
        number, number, f"B{number:03}", *plant, unit, DAY, used, made, cycle
    )


def stay(
    number: int = 1,
    stage: str = "P1",
    rank: int = 2,
    days: int | None = None,
    end: StayEnd = StayEnd.RUNNING,
    moved: bool = False,
    is_open: bool = True,
) -> Stay:
    finished = days is not None
    return Stay(
        number,
        f"B{number:03}",
        stage,
        rank,
        DAY,
        DAY + timedelta(days=days or 0) if moved or finished else None,
        StayEnd.FINISHED if finished else end,
        days,
        is_open,
        plant_pk=1,
    )


def line(
    number: int = 1,
    days: int | None = None,
    end: LineEnd = LineEnd.NOT_YET,
    plant: tuple[int, str] = ALPHA,
) -> LineCounted:
    arrived = days is not None
    return LineCounted(
        number,
        f"B{number:03}",
        *plant,
        DAY,
        LineEnd.ARRIVED if arrived else end,
        DAY + timedelta(days=days) if days is not None else None,
        number if arrived else None,
        f"B{number:03}" if arrived else None,
        days,
    )


@pytest.mark.parametrize(
    ("used", "made", "days", "factor"),
    [(5, 55, 28, "11.0"), (8, 66, 21, "8.3")],  # 8.25 goes up
)
def test_ac13_the_hand_fixtures(used: int, made: int, days: int, factor: str) -> None:
    [cell] = factor_cells(session(n, used, made, days) for n in range(1, 6))

    assert (str(cell.factor), cell.cycle_days) == (factor, Decimal(days))
    assert (cell.sessions, cell.used, cell.made) == (5, 5 * used, 5 * made)


def test_ac10_sessions_are_summed_not_averaged() -> None:
    """Σ made ÷ Σ used = 23 ÷ 17; the mean of the ratios would be 2.8."""
    found = [session(1, 1, 10), session(2, 13, 10)]
    found += [session(n, 1, 1) for n in range(3, 6)]

    [cell] = factor_cells(found)

    assert (cell.used, cell.made, str(cell.factor)) == (17, 23, "1.4")


@pytest.mark.parametrize(
    ("cycles", "median"),
    [([30, 10, 20, 50, 40], "30"), ([30, 10, 20, 50, 40, 60], "35"),
     ([1, 2, 3, 4, 5, 6], "3.5")],
)  # fmt: skip
def test_ac11_the_median_cycle(cycles: list[int], median: str) -> None:
    [cell] = factor_cells(session(n, cycle=c) for n, c in enumerate(cycles))

    assert cell.cycle_days == Decimal(median)


@pytest.mark.parametrize(("number", "shown"), [(4, False), (5, True)])
def test_ac17_a_factor_from_5_sessions(number: int, shown: bool) -> None:
    [cell] = factor_cells(session(n) for n in range(number))

    assert (cell.factor is not None, cell.cycle_days is not None) == (shown, shown)


def test_f5_a_session_without_a_cycle_still_counts_in_the_factor() -> None:
    found = [session(n) for n in range(4)] + [session(9, cycle=None)]

    [cell] = factor_cells(found)

    assert (cell.sessions, cell.with_cycle, str(cell.factor)) == (5, 4, "11.0")
    assert cell.cycle_days is None  # 4 cycles: below the minimum


def test_ac10_units_and_plants_are_their_own_lines_in_label_order() -> None:
    found = factor_cells([session(1, plant=BETA), session(2), session(3, unit="plant")])

    assert [(c.key, c.count_unit) for c in found] == [
        ("1", "plant"),
        ("1", "vessel"),
        ("2", "vessel"),
    ]


def test_f9_f10_what_a_stage_line_adds_up() -> None:
    found = [stay(n, days=d) for n, d in enumerate([10, 20, 30, 40, 50])]
    found += [
        stay(5),  # running, not moved on
        stay(6, end=StayEnd.ENDED, is_open=False),
        stay(7, end=StayEnd.ENDED, moved=True, is_open=False),  # a grandchild's
        stay(8, end=StayEnd.RUNNING, moved=True),
    ]

    [cell] = stage_cells(found)

    assert (cell.entered, cell.moved_on, cell.still_open) == (9, 7, 1)
    assert (cell.finished, cell.running, cell.ended) == (5, 2, 2)
    assert (str(cell.percent), cell.median_days) == ("77.8", Decimal(30))


@pytest.mark.parametrize(("number", "shown"), [(4, False), (5, True)])
def test_ac17_a_conversion_from_5_batches(number: int, shown: bool) -> None:
    [cell] = stage_cells(stay(n) for n in range(number))

    assert (cell.percent is not None) is shown


@pytest.mark.parametrize(("number", "shown"), [(4, False), (5, True)])
def test_ac17_median_days_from_5_finished_stays(number: int, shown: bool) -> None:
    found = [stay(n, days=7) for n in range(number)]
    found += [stay(n) for n in range(10, 15)]

    [cell] = stage_cells(found)

    assert cell.finished == number
    assert (cell.median_days is not None) is shown


def test_f11_stages_in_stage_order() -> None:
    found = stage_cells([stay(1, "A1", 4), stay(2, "S0", 0), stay(3, "P1", 2)])

    assert [cell.key for cell in found] == ["S0", "P1", "A1"]


@pytest.mark.parametrize(
    ("days", "weeks"),
    [
        ([266, 266, 266, 266, 266], "38.0"),
        ([1, 2, 270, 400, 500], "38.6"),
        ([7, 14, 70, 71, 80, 90], "10.1"),  # 70.5 days = 10.07 weeks
    ],
)
def test_f12_the_median_weeks(days: list[int], weeks: str) -> None:
    [cell] = saleable_cells(line(n, d) for n, d in enumerate(days))

    assert str(cell.median_weeks) == weeks


@pytest.mark.parametrize(("number", "shown"), [(4, False), (5, True)])
def test_ac17_weeks_from_5_lines_that_arrived(number: int, shown: bool) -> None:
    found = [line(n, 70) for n in range(number)]
    found += [line(8), line(9, end=LineEnd.ENDED)]

    [cell] = saleable_cells(found)

    assert (cell.lines, cell.arrived, cell.not_yet, cell.ended) == (
        number + 2,
        number,
        1,
        1,
    )
    assert (cell.median_weeks is not None) is shown


def test_f12_plants_by_label() -> None:
    found = saleable_cells([line(1, plant=BETA), line(2)])

    assert [cell.key for cell in found] == ["1", "2"]


@pytest.mark.parametrize("build", [factor_cells, stage_cells, saleable_cells])
def test_nothing_counted_no_lines(build) -> None:  # type: ignore[no-untyped-def]
    assert build([]) == ()
