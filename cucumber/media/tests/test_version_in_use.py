"""U3.4b AC19, F2, F7: which version is in use on a date. Pure: no database.

Red until G3: `version_in_use` is a stub.
"""

from datetime import date

import pytest

from cucumber.media.reading import version_in_use

V1 = (1, date(2026, 11, 2))
V2 = (2, date(2026, 11, 10))
V3 = (3, date(2026, 11, 12))  # saved on the 15th, back-dated to the 12th


@pytest.mark.parametrize(
    ("on", "expected"),
    [
        (date(2026, 11, 1), None),  # before version 1: "no recipe yet" (F7)
        (date(2026, 11, 2), 1),  # on its own day
        (date(2026, 11, 9), 1),  # between versions
        (date(2026, 11, 10), 2),
        (date(2026, 11, 11), 2),
        (date(2026, 11, 12), 3),  # a back-dated version from its date
        (date(2027, 1, 1), 3),
    ],
)
def test_the_highest_version_dated_on_or_before_the_day(
    on: date, expected: int | None
) -> None:
    assert version_in_use([V1, V2, V3], on) == expected


def test_no_versions_is_none() -> None:
    assert version_in_use([], date(2026, 11, 2)) is None


def test_q1_two_versions_on_one_day_the_higher_number_is_in_use() -> None:
    same_day = (2, V1[1])

    assert version_in_use([V1, same_day], V1[1]) == 2


def test_the_order_given_does_not_matter() -> None:
    assert version_in_use([V3, V1, V2], date(2026, 11, 11)) == 2
