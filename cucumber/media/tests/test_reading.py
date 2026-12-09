"""U3.4a AC1, AC3, F3, F13, design §4.2: reading recipes and what changed.

`compare` is a pure function, tried here without the database. The readers
are tried on versions saved through the service. Red until G3: stubs.
"""

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from django.contrib.auth.models import User

from cucumber.accounts.services import anonymise
from cucumber.core.tests.stock import make_staff
from cucumber.media.reading import (
    Comparison,
    LineChange,
    LineChangeKind,
    MediumListed,
    ShownLine,
    Version,
    compare,
    current_recipe,
    media_overview,
    recipe_of,
    versions_of,
)
from cucumber.media.tests.support import (
    EXISTING_CODES,
    G_L,
    MG_L,
    MS_WITH_BA,
    add_stock_items,
    first_version,
    line,
    recipe,
    save_next,
)
from cucumber.references.lists import ListName
from cucumber.references.tests.support import switched_off

CODE = "M003"
SAVED_AT = datetime(2026, 11, 20, 3, 0, tzinfo=UTC)

BA = ShownLine("cmp_ba", "BA", Decimal("0.5"), MG_L, "mg/L")
SUGAR = ShownLine("cmp_sugar", "Sugar", Decimal("30"), G_L, "g/L")
NAA = ShownLine("cmp_naa", "NAA", Decimal("0.1"), MG_L, "mg/L")


def version(
    number: int,
    *lines: ShownLine,
    base: str = "MS",
    ph: Decimal | None = Decimal("5.8"),
    note: str = "",
) -> Version:
    return Version(
        media_code=CODE,
        version_no=number,
        base_medium=base,
        target_ph=ph,
        note=note,
        reason="Why",
        saved_at=SAVED_AT,
        saved_by="Mali",
        in_use_from=SAVED_AT.date(),
        lines=lines,
    )


# ------------------------------------------------------ AC3: compare, no DB


def test_ac3_the_same_recipe_has_no_change() -> None:
    assert compare(version(1, BA, SUGAR), version(2, BA, SUGAR)) == Comparison(
        False, False, False, ()
    )


def test_ac3_row_order_is_not_a_change() -> None:
    assert compare(version(1, BA, SUGAR), version(2, SUGAR, BA)).lines == ()


def test_ac3_a_row_added_and_a_row_removed_are_named_by_component() -> None:
    found = compare(version(1, BA, SUGAR), version(2, BA, NAA))

    assert found.lines == (
        LineChange("cmp_naa", LineChangeKind.ADDED, None, NAA),
        LineChange("cmp_sugar", LineChangeKind.REMOVED, SUGAR, None),
    )


@pytest.mark.parametrize(
    "after",
    [
        ShownLine("cmp_ba", "BA", Decimal("1"), MG_L, "mg/L"),
        ShownLine("cmp_ba", "BA", Decimal("0.5"), G_L, "g/L"),
    ],
    ids=["amount", "unit"],
)
def test_ac3_a_new_amount_or_unit_is_a_changed_row(after: ShownLine) -> None:
    found = compare(version(1, BA), version(2, after))

    assert found.lines == (LineChange("cmp_ba", LineChangeKind.CHANGED, BA, after),)


def test_ac3_the_same_amount_written_another_way_is_no_change() -> None:
    same = ShownLine("cmp_ba", "BA", Decimal("0.5000"), MG_L, "mg/L")

    assert compare(version(1, BA), version(2, same)).lines == ()


def test_ac3_base_ph_and_note_are_each_marked() -> None:
    old = version(1, BA)

    assert compare(old, version(2, BA, base="1/2 MS")).base_medium_changed
    assert compare(old, version(2, BA, ph=None)).target_ph_changed
    assert compare(old, version(2, BA, note="Autoclave")).note_changed
    assert compare(old, version(2, BA, note="Autoclave")).base_medium_changed is False


def test_ac3_an_older_version_may_be_compared_with_a_newer_one_either_way() -> None:
    forward = compare(version(1, BA), version(2, BA, NAA))
    backward = compare(version(2, BA, NAA), version(1, BA))

    assert [change.kind for change in forward.lines] == [LineChangeKind.ADDED]
    assert [change.kind for change in backward.lines] == [LineChangeKind.REMOVED]


# ------------------------------------------------------- the readers (DB)


@pytest.fixture
def saved_twice(db: None, tech: User) -> None:
    add_stock_items()
    first_version(tech)
    save_next(tech, recipe(line("cmp_ba", "1"), ph="5.7"), based_on=1, reason="More")


@pytest.mark.django_db
def test_ac1_the_current_recipe_is_the_newest(saved_twice: None) -> None:
    current = current_recipe(CODE)

    assert current is not None
    assert current.version_no == 2
    assert current.target_ph == Decimal("5.7")
    assert current.reason == "More"
    assert current.lines == (ShownLine("cmp_ba", "BA", Decimal("1"), MG_L, "mg/L"),)


@pytest.mark.django_db
def test_ac3_an_old_version_stays_readable(saved_twice: None) -> None:
    old = recipe_of(CODE, 1)

    assert old is not None
    assert old.lines == (BA, SUGAR)
    assert old.reason == "First recipe"


@pytest.mark.django_db
def test_an_unknown_version_reads_as_none(saved_twice: None) -> None:
    assert recipe_of(CODE, 3) is None
    assert recipe_of("M999", 1) is None
    assert current_recipe("M001") is None


@pytest.mark.django_db
def test_ac3_the_versions_are_listed_newest_first_with_who_and_why(
    saved_twice: None, tech: User
) -> None:
    listed = versions_of(CODE)

    assert [(row.version_no, row.reason) for row in listed] == [
        (2, "More"),
        (1, "First recipe"),
    ]
    assert {row.saved_by for row in listed} == {tech.first_name or tech.email}
    assert listed[0].saved_at >= listed[1].saved_at


@pytest.mark.django_db
def test_the_overview_lists_every_code_with_its_current_version(
    saved_twice: None,
) -> None:
    switched_off(ListName.MEDIA_CODES, "M004")

    overview = {row.code: row for row in media_overview()}

    assert sorted(overview) == EXISTING_CODES
    assert overview[CODE].version_no == 2
    assert overview[CODE].saved_at is not None
    assert overview["M001"] == MediumListed(
        "M001", overview["M001"].label, True, None, None
    )
    assert overview["M004"].active is False


@pytest.mark.django_db
def test_f13_an_anonymised_author_shows_as_former_staff(db: None) -> None:
    add_stock_items()
    author = make_staff("mali", "tech")
    first_version(author, made=MS_WITH_BA)

    anonymise(User.objects.get(pk=author.pk))

    current = current_recipe(CODE)
    assert current is not None
    assert current.saved_by == f"Former staff #{author.pk}"
    assert versions_of(CODE)[0].saved_by == f"Former staff #{author.pk}"
