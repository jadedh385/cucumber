"""U3.4b AC14, AC15, AC18, D-22, design F5, F6, §4.3: the figures, from the
counted batches. Pure: no database.

Red until G3: `figures` is a stub.
"""

import dataclasses
from datetime import date
from decimal import Decimal

import pytest

from cucumber.batches.media_results import MIN_BATCHES, BatchCounted, Figure, figures

DAY = date(2026, 11, 20)


def counted(
    version_no: int | None = 2,
    *,
    unit: str = "vessel",
    put_on: int = 20,
    contaminated: int = 1,
    is_open: bool = False,
    batch_id: int = 1,
) -> BatchCounted:
    return BatchCounted(
        batch_id=batch_id,
        shown_id=f"PHL004 · B{batch_id:03}",
        entered_on=DAY,
        stage="P2",
        count_unit=unit,
        put_on=put_on,
        contaminated=contaminated,
        is_open=is_open,
        version_no=version_no,
    )


def several(number: int, **values: object) -> list[BatchCounted]:
    return [counted(batch_id=index, **values) for index in range(1, number + 1)]  # type: ignore[arg-type]


def test_ac15_the_minimum_is_5_batches() -> None:
    assert MIN_BATCHES == 5


def test_ac15_below_the_minimum_no_figure_only_the_count() -> None:
    [figure] = figures(several(MIN_BATCHES - 1))

    assert figure.percent is None
    assert figure.batches == MIN_BATCHES - 1


def test_ac14_from_the_minimum_the_contamination_percent() -> None:
    [figure] = figures(several(MIN_BATCHES))  # 5 of 100

    assert figure == Figure(
        version_no=2,
        count_unit="vessel",
        batches=5,
        still_open=0,
        put_on=100,
        contaminated=5,
        percent=Decimal("5.0"),
    )


@pytest.mark.parametrize(
    ("contaminated", "put_on", "percent"),
    [
        (0, 50, "0.0"),
        (1, 3, "33.3"),
        (2, 3, "66.7"),
        (1, 16, "6.3"),  # 6.25: half up, never to even
        (1, 8, "12.5"),
        (50, 50, "100.0"),
    ],
)
def test_f5_rounded_half_up_to_one_decimal(
    contaminated: int, put_on: int, percent: str
) -> None:
    batches = [
        counted(put_on=put_on, contaminated=contaminated),
        *several(MIN_BATCHES - 1, put_on=0, contaminated=0),
    ]

    [figure] = figures(batches)

    assert figure.percent == Decimal(percent)


def test_f6_open_batches_count_and_say_so() -> None:
    batches = [*several(3, is_open=True), *several(2)]

    [figure] = figures(batches)

    assert (figure.batches, figure.still_open) == (5, 3)
    assert figure.percent is not None


def test_d22_jars_and_plants_are_never_added_together() -> None:
    batches = [*several(5, unit="vessel"), *several(5, unit="plant", put_on=10)]

    found = {(each.count_unit, each.put_on) for each in figures(batches)}

    assert found == {("vessel", 100), ("plant", 50)}


def test_newest_version_first_before_version_1_last_units_by_key() -> None:
    batches = [
        counted(None),
        counted(1),
        counted(3, unit="vessel"),
        counted(3, unit="plant"),
        counted(2),
    ]

    order = [(each.version_no, each.count_unit) for each in figures(batches)]

    assert order == [
        (3, "plant"),
        (3, "vessel"),
        (2, "vessel"),
        (1, "vessel"),
        (None, "vessel"),
    ]


def test_f7_before_version_1_has_the_same_minimum() -> None:
    found = figures([*several(4, version_no=None), *several(5, version_no=1)])

    by_version = {each.version_no: each.percent for each in found}
    assert by_version[None] is None
    assert by_version[1] == Decimal("5.0")


def test_no_batches_no_figures() -> None:
    assert figures([]) == ()


def test_ac18_no_multiplication_figure() -> None:
    names = [field.name for field in dataclasses.fields(Figure)]

    assert not [name for name in names if "multipl" in name or "made" in name]
