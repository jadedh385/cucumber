"""U3.4a AC1, AC2, AC4, AC5, AC10, design §4.1, §6: saving a recipe version.

Each refusal is checked by its rule name (design §6), with nothing written:
no media table changed and no audit row. Red until G3: `save_version` is a
stub and the media tables don't exist.
"""

import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest
from django.contrib.auth.models import User
from django.db import connection, transaction

from cucumber.accounts import permissions
from cucumber.core import audit
from cucumber.core.refusals import Refused
from cucumber.core.tests.rows import as_system, fetch_one, insert
from cucumber.core.tests.stock import (
    make_staff,
    not_allowed,
    refused,
)
from cucumber.core.tests.trail import audit_mark, audit_rows_since, only_row
from cucumber.media import services
from cucumber.media.models import NOTE_MAX
from cucumber.media.services import RECIPE_MAX_LINES, Line, VersionSaved, save_version
from cucumber.media.tests.support import (
    COMPONENTS,
    G_L,
    LINES,
    MG_L,
    MS_WITH_BA,
    UNITS,
    VERSIONS,
    add_stock_items,
    first_version,
    is_committing,
    line,
    lines_of,
    nothing_written,
    recipe,
    restore_media_rows,
    save_next,
    switch_item_off,
    version_numbers,
)
from cucumber.references import labels
from cucumber.references.lists import ListName
from cucumber.references.tests.support import switched_off

pytestmark = pytest.mark.django_db

CODE = "M003"


@pytest.fixture(autouse=True)
def stock_items(request: pytest.FixtureRequest) -> None:
    """The stock items; a committing test restores its own after the flush."""
    if is_committing(request):
        return
    request.getfixturevalue("db")
    add_stock_items()


def version_row(code: str, version_no: int) -> tuple[object, ...]:
    """(base_medium, target_ph, note, reason, created_by) of one version."""
    return fetch_one(
        "SELECT base_medium, target_ph, note, reason, created_by"
        " FROM media_recipe_versions WHERE media_code = %s AND version_no = %s",
        [code, version_no],
    )


# ------------------------------------------------------------ AC1, AC2: saved


def test_ac1_a_tech_saves_the_first_version_with_its_rows_in_order(
    tech: User,
) -> None:
    saved = save_version(tech, CODE, MS_WITH_BA, reason="First recipe", based_on=None)

    assert saved == VersionSaved(CODE, 1)
    assert version_row(CODE, 1) == ("MS", Decimal("5.8"), "", "First recipe", tech.pk)
    assert lines_of(CODE, 1) == [
        (1, "cmp_ba", Decimal("0.5"), MG_L),
        (2, "cmp_sugar", Decimal("30"), G_L),
    ]


@pytest.mark.parametrize("who", ["admin", "supervisor", "tech"])
def test_ac8_every_worker_saves_a_version(
    who: str, request: pytest.FixtureRequest
) -> None:
    person: User = request.getfixturevalue(who)

    assert first_version(person) == 1


def test_ac2_a_change_is_a_new_version_and_the_old_one_is_kept(tech: User) -> None:
    first_version(tech)
    before = (version_row(CODE, 1), lines_of(CODE, 1))
    changed = recipe(line("cmp_ba", "1"), line("cmp_sugar", "30", G_L), ph="5.7")

    saved = save_next(tech, changed, based_on=1, reason="More BA")

    assert saved == VersionSaved(CODE, 2)
    assert (version_row(CODE, 1), lines_of(CODE, 1)) == before
    assert version_row(CODE, 2)[1:4] == (Decimal("5.7"), "", "More BA")
    assert lines_of(CODE, 2)[0] == (1, "cmp_ba", Decimal("1"), MG_L)


def test_f4_a_base_medium_alone_is_a_recipe(tech: User) -> None:
    """Plain water agar has no rows."""
    assert first_version(tech, made=recipe(base="Water agar", ph="")) == 1
    assert version_row(CODE, 1)[:2] == ("Water agar", None)
    assert lines_of(CODE, 1) == []


def test_f4_rows_alone_are_a_recipe(tech: User) -> None:
    assert first_version(tech, made=recipe(line("cmp_ba", "0.5"), base="")) == 1


def test_f12_the_highest_and_smallest_amounts_are_kept_exactly(tech: User) -> None:
    made = recipe(line("cmp_ba", "0.0001"), line("cmp_sugar", "999999"))

    first_version(tech, made=made)

    assert [row[2] for row in lines_of(CODE, 1)] == [
        Decimal("0.0001"),
        Decimal("999999"),
    ]


def test_text_is_stored_trimmed_and_in_nfc(tech: User) -> None:
    made = recipe(base="  1/2 MS  ", note="Café\nline two ", ph="")

    save_version(tech, CODE, made, reason="  First  ", based_on=None)

    assert version_row(CODE, 1)[:4] == ("1/2 MS", None, "Café\nline two", "First")


# --------------------------------------------------------- AC4: the numbers


def test_ac4_versions_are_numbered_1_2_3_per_code(tech: User) -> None:
    first_version(tech)
    save_next(tech, recipe(line("cmp_ba", "1")), based_on=1)
    save_next(tech, recipe(line("cmp_ba", "2")), based_on=2)
    first_version(tech, code="M001")

    assert version_numbers(CODE) == [1, 2, 3]
    assert version_numbers("M001") == [1]


@pytest.mark.parametrize(
    "based_on",
    [None, 0, 2, "1x", "", " ", "999999999999999999999"],
    ids=["none", "zero", "ahead", "not a number", "blank", "space", "huge"],
)
def test_f1_a_save_from_a_page_that_is_not_the_latest_is_refused(
    tech: User, based_on: Any
) -> None:
    first_version(tech)

    with nothing_written(), refused("recipe_changed_meanwhile"):
        save_version(
            tech, CODE, recipe(line("cmp_ba", "9")), reason="Late", based_on=based_on
        )


def test_f1_a_stale_page_after_a_second_save_is_refused(tech: User) -> None:
    first_version(tech)
    save_next(tech, recipe(line("cmp_ba", "1")), based_on=1)

    with nothing_written(), refused("recipe_changed_meanwhile"):
        save_next(tech, recipe(line("cmp_ba", "2")), based_on=1)


def test_f1_a_first_save_that_names_a_version_is_refused(tech: User) -> None:
    with nothing_written(), refused("recipe_changed_meanwhile"):
        save_next(tech, MS_WITH_BA, based_on=1)


def test_f1_a_first_save_from_the_form_posts_a_blank_version(tech: User) -> None:
    """The edit page of a medium with no recipe posts `based_on=""` (§13)."""
    saved = save_version(tech, CODE, MS_WITH_BA, reason="First", based_on="")

    assert saved == VersionSaved(CODE, 1)


def test_f1_a_first_save_with_only_a_space_for_a_version_is_refused(
    tech: User,
) -> None:
    with nothing_written(), refused("recipe_changed_meanwhile"):
        save_version(tech, CODE, MS_WITH_BA, reason="First", based_on=" ")


def test_f1_based_on_may_come_as_the_posted_text(tech: User) -> None:
    first_version(tech)

    saved = save_version(
        tech, CODE, recipe(line("cmp_ba", "1")), reason="From the form", based_on="1"
    )

    assert saved.version_no == 2


# ------------------------------------------------- AC5: refused, nothing saved


def test_ac5_a_save_with_nothing_changed_is_refused(tech: User) -> None:
    first_version(tech)

    with nothing_written(), refused("recipe_nothing_changed"):
        save_next(tech, MS_WITH_BA, based_on=1, reason="Another reason")


def test_f11_rows_in_another_order_are_not_a_change(tech: User) -> None:
    first_version(tech)
    swapped = recipe(*reversed(MS_WITH_BA.lines))

    with nothing_written(), refused("recipe_nothing_changed"):
        save_next(tech, swapped, based_on=1)


def test_f11_the_same_amount_written_another_way_is_not_a_change(tech: User) -> None:
    first_version(tech)
    same = recipe(line("cmp_ba", "0.50"), line("cmp_sugar", "30.0", G_L), ph="5.8")

    with nothing_written(), refused("recipe_nothing_changed"):
        save_next(tech, same, based_on=1)


@pytest.mark.parametrize(
    "changed",
    [
        recipe(*MS_WITH_BA.lines, base="1/2 MS"),
        recipe(*MS_WITH_BA.lines, ph="5.7"),
        recipe(*MS_WITH_BA.lines, ph=""),
        recipe(*MS_WITH_BA.lines, note="Autoclave 20 min"),
        recipe(line("cmp_ba", "0.5")),
        recipe(*MS_WITH_BA.lines, line("cmp_naa", "0.1")),
        recipe(line("cmp_ba", "0.5", G_L), line("cmp_sugar", "30", G_L)),
    ],
    ids=["base", "ph", "ph cleared", "note", "row removed", "row added", "unit"],
)
def test_f11_each_part_of_a_recipe_counts_as_a_change(
    tech: User, changed: services.Recipe
) -> None:
    first_version(tech)

    assert save_next(tech, changed, based_on=1).version_no == 2


@pytest.mark.parametrize("reason", ["", "   ", "\n"])
def test_ac5_a_save_without_a_reason_is_refused(tech: User, reason: str) -> None:
    with nothing_written(), refused("recipe_reason_missing"):
        save_version(tech, CODE, MS_WITH_BA, reason=reason, based_on=None)


# ------------------------------------------------- design §6: each input rule


def test_f4_no_base_and_no_row_is_refused(tech: User) -> None:
    with nothing_written(), refused("recipe_empty"):
        first_version(tech, made=recipe(base="  ", ph=""))


def test_f4_thirty_one_rows_are_refused(tech: User) -> None:
    """The cap is checked before the database (step 3), so the keys needn't exist."""
    many = tuple(line(f"cmp_x{number}", "1") for number in range(RECIPE_MAX_LINES + 1))

    with nothing_written(), refused("recipe_too_many_lines"):
        first_version(tech, made=recipe(*many))


def test_f4_thirty_rows_are_a_recipe(tech: User) -> None:
    with as_system():
        for number in range(RECIPE_MAX_LINES):
            insert(
                COMPONENTS, {"code": f"cmp_x{number}", "label": f"X{number}"}, "code"
            )
    many = tuple(line(f"cmp_x{number}", "1") for number in range(RECIPE_MAX_LINES))

    first_version(tech, made=recipe(*many))

    assert len(lines_of(CODE, 1)) == RECIPE_MAX_LINES


def test_f4_a_component_twice_is_refused(tech: User) -> None:
    twice = recipe(line("cmp_ba", "0.5"), line("cmp_ba", "1", G_L))

    with nothing_written(), refused("recipe_component_repeated"):
        first_version(tech, made=twice)


@pytest.mark.parametrize(
    "part",
    [Line("cmp_ba", "", MG_L), Line("cmp_ba", "1", ""), Line("", "1", MG_L)],
    ids=["no amount", "no unit", "no component"],
)
def test_a_row_part_filled_is_refused(tech: User, part: Line) -> None:
    with nothing_written(), refused("recipe_line_incomplete"):
        first_version(tech, made=recipe(part))


@pytest.mark.parametrize(
    "amount",
    [
        "0",
        "0.0000",
        "-1",
        "1000000",
        "999999.00001",
        "0.00004",
        "1e3",
        "NaN",
        "Infinity",
        "1_000",
        "1,5",
        "١٢",  # Arabic-Indic digits
        "１",  # a full-width 1
        ".5",
        "5.",
        "abc",
    ],
)
def test_f12_a_bad_amount_is_refused_never_rounded(tech: User, amount: str) -> None:
    with nothing_written(), refused("recipe_amount_invalid"):
        first_version(tech, made=recipe(line("cmp_ba", amount)))


@pytest.mark.parametrize("ph", ["14.1", "15", "-1", "5.75", "abc", "NaN", "1e1", "٥"])
def test_a_bad_ph_is_refused(tech: User, ph: str) -> None:
    with nothing_written(), refused("recipe_ph_invalid"):
        first_version(tech, made=recipe(*MS_WITH_BA.lines, ph=ph))


@pytest.mark.parametrize("ph", ["0", "14", "5.8", "14.0"])
def test_a_ph_from_0_to_14_is_kept(tech: User, ph: str) -> None:
    first_version(tech, made=recipe(*MS_WITH_BA.lines, ph=ph))

    assert version_row(CODE, 1)[1] == Decimal(ph)


@pytest.mark.parametrize(
    ("field", "limit", "rule"),
    [
        ("base", 100, "recipe_base_too_long"),
        ("note", 1000, "recipe_note_too_long"),
        ("reason", 500, "recipe_reason_too_long"),
    ],
)
def test_each_text_has_its_own_limit(
    tech: User, field: str, limit: int, rule: str
) -> None:
    def save_with(text: str) -> object:
        parts = {"base": "MS", "note": "", "reason": "Why"} | {field: text}
        made = recipe(*MS_WITH_BA.lines, base=parts["base"], note=parts["note"])
        return save_version(tech, CODE, made, reason=parts["reason"], based_on=None)

    with nothing_written(), refused(rule):
        save_with("x" * (limit + 1))
    assert save_with("x" * limit) == VersionSaved(CODE, 1)


@pytest.mark.parametrize("field", ["base", "note", "reason"])
@pytest.mark.parametrize("hidden", ["​", "‮", "\x00", "\x07", " "], ids=repr)
def test_a_hidden_character_in_any_text_is_refused(
    tech: User, field: str, hidden: str
) -> None:
    parts = {"base": "MS", "note": "", "reason": "Why"} | {field: f"a{hidden}b"}
    made = recipe(*MS_WITH_BA.lines, base=parts["base"], note=parts["note"])

    with nothing_written(), refused("recipe_text_chars"):
        save_version(tech, CODE, made, reason=parts["reason"], based_on=None)


@pytest.mark.parametrize("field", ["base", "reason"])
def test_a_newline_is_refused_outside_the_note(tech: User, field: str) -> None:
    parts = {"base": "MS", "reason": "Why"} | {field: "one\ntwo"}
    made = recipe(*MS_WITH_BA.lines, base=parts["base"])

    with nothing_written(), refused("recipe_text_chars"):
        save_version(tech, CODE, made, reason=parts["reason"], based_on=None)


# ------------------------------------------------ F5, F6: items and codes off


def test_f5_a_new_row_with_a_switched_off_component_is_refused(tech: User) -> None:
    switch_item_off(COMPONENTS, "cmp_naa")

    with nothing_written(), refused("recipe_item_off"):
        first_version(tech, made=recipe(line("cmp_naa", "0.1")))


def test_f5_a_new_row_with_a_switched_off_unit_is_refused(tech: User) -> None:
    switch_item_off(UNITS, G_L)

    with nothing_written(), refused("recipe_item_off"):
        first_version(tech, made=recipe(line("cmp_sugar", "30", G_L)))


def test_f5_ac6a_a_row_carried_over_keeps_its_switched_off_items(
    tech: User,
) -> None:
    first_version(tech)
    switch_item_off(COMPONENTS, "cmp_sugar")
    switch_item_off(UNITS, G_L)

    saved = save_next(
        tech, recipe(*MS_WITH_BA.lines, ph="5.7"), based_on=1, reason="pH only"
    )

    assert saved.version_no == 2
    assert lines_of(CODE, 2)[1] == (2, "cmp_sugar", Decimal("30"), G_L)


def test_f5_a_carried_over_row_with_a_new_amount_needs_an_active_component(
    tech: User,
) -> None:
    first_version(tech)
    switch_item_off(COMPONENTS, "cmp_sugar")
    more_sugar = recipe(line("cmp_ba", "0.5"), line("cmp_sugar", "20", G_L))

    with nothing_written(), refused("recipe_item_off"):
        save_next(tech, more_sugar, based_on=1)


def test_an_unknown_component_is_refused(tech: User) -> None:
    with nothing_written(), refused("list_item_unknown"):
        first_version(tech, made=recipe(line("cmp_nothing", "1")))


def test_an_unknown_unit_is_refused(tech: User) -> None:
    with nothing_written(), refused("list_item_unknown"):
        first_version(tech, made=recipe(line("cmp_ba", "1", "unit_nothing")))


def test_f6_a_switched_off_medium_takes_no_new_version(tech: User) -> None:
    switched_off(ListName.MEDIA_CODES, CODE)

    with nothing_written(), refused("media_code_off"):
        first_version(tech)


def test_an_unknown_medium_is_refused(tech: User) -> None:
    with nothing_written(), refused("list_item_unknown"):
        first_version(tech, code="M999")


# ----------------------------------------------- AC8: the role, in the service


@pytest.mark.parametrize(
    ("who", "rule"),
    [
        ("read_only", "role_not_allowed"),
        ("no_role", "role_not_allowed"),
        ("deactivated_tech", "account_not_active"),
    ],
)
def test_ac8_only_an_active_worker_saves(
    who: str, rule: str, request: pytest.FixtureRequest
) -> None:
    person: User = request.getfixturevalue(who)

    with nothing_written(), not_allowed(rule):
        first_version(person)


def test_ac8_the_role_is_checked_before_any_input(read_only: User) -> None:
    with nothing_written(), not_allowed():
        save_version(read_only, "M999", recipe(base=""), reason="", based_on="x")


# ------------------------------------------------------- AC10: the audit row


def test_ac10_a_save_writes_one_audit_row_naming_code_version_and_reason(
    tech: User,
) -> None:
    first_version(tech)
    mark = audit_mark()

    save_next(tech, recipe(line("cmp_ba", "1")), based_on=1, reason="More BA")

    row = only_row(mark, VERSIONS)
    assert len(audit_rows_since(mark)) == 1, "lines carry no audit row (F10)"
    assert row.action == "insert"
    assert row.actor_id == tech.pk
    assert row.after is not None
    assert {
        key: row.after[key]
        for key in ("media_code", "version_no", "reason", "created_by")
    } == {
        "media_code": CODE,
        "version_no": 2,
        "reason": "More BA",
        "created_by": tech.pk,
    }
    assert audit_rows_since(mark, LINES) == []


# ----------------------------------- the house order: require, audited, save


@pytest.fixture
def order(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """What `require` and `audited` saw, in order, with the real ones working."""
    seen: list[str] = []
    real_require, real_audited = permissions.require, audit.audited

    def spy_require(user: User, permission: permissions.Permission) -> Any:
        seen.append(f"require {permission}")
        return real_require(user, permission)

    @contextmanager
    def spy_audited(*args: Any, **kwargs: Any) -> Iterator[None]:
        seen.append("audited entered")
        with real_audited(*args, **kwargs):
            yield
        seen.append("audited left")

    # Imported by name (design §4.1), so a missing one fails here.
    monkeypatch.setattr(services, "require", spy_require)
    monkeypatch.setattr(services, "audited", spy_audited)
    return seen


def test_the_permission_comes_first_then_audited_then_the_save(
    tech: User, order: list[str]
) -> None:
    first_version(tech)

    assert order == ["require edit_media", "audited entered", "audited left"]


@pytest.mark.parametrize(
    ("change", "rule"),
    [
        (recipe(base="", ph=""), "recipe_empty"),
        (recipe(line("cmp_ba", "0")), "recipe_amount_invalid"),
        (recipe(*MS_WITH_BA.lines, ph="15"), "recipe_ph_invalid"),
    ],
    ids=["empty", "amount", "ph"],
)
def test_a_rule_that_needs_no_database_never_gets_as_far_as_audited(
    tech: User, order: list[str], change: services.Recipe, rule: str
) -> None:
    with refused(rule):
        first_version(tech, made=change)

    assert order == ["require edit_media"]


# ----------------------------------------------- F1: two saves at the same time


def in_threads(*calls: Callable[[], object]) -> list[object]:
    """Run each call on its own connection, released together; each one's
    answer: what it returned, or the rule that refused it."""
    start = threading.Barrier(len(calls))
    answers: list[object] = [None] * len(calls)

    def run(index: int, call: Callable[[], object]) -> None:
        try:
            start.wait()
            answers[index] = call()
        except Refused as refusal:
            answers[index] = refusal.rule
        finally:
            connection.close()

    threads = [
        threading.Thread(target=run, args=(index, call))
        for index, call in enumerate(calls)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return answers


@pytest.mark.django_db(transaction=True)
def test_f1_two_saves_from_the_same_page_at_once_keep_one() -> None:
    restore_media_rows()
    first, second = make_staff("tech_a", "tech"), make_staff("tech_b", "tech")
    first_version(first)

    answers = in_threads(
        lambda: save_next(first, recipe(line("cmp_ba", "1")), based_on=1),
        lambda: save_next(second, recipe(line("cmp_ba", "2")), based_on=1),
    )

    assert VersionSaved(CODE, 2) in answers
    assert "recipe_changed_meanwhile" in answers
    assert version_numbers(CODE) == [1, 2]


@pytest.mark.django_db(transaction=True)
def test_f1_two_first_saves_at_once_keep_one() -> None:
    restore_media_rows()
    first, second = make_staff("tech_a", "tech"), make_staff("tech_b", "tech")

    answers = in_threads(
        lambda: first_version(first),
        lambda: first_version(second, made=recipe(line("cmp_ba", "2"))),
    )

    assert 1 in answers
    assert "recipe_changed_meanwhile" in answers
    assert version_numbers(CODE) == [1]


# ------------------------------------------------------------ G4 review fixes


def test_g4_a_browser_s_line_breaks_are_stored_as_newlines(tech: User) -> None:
    """A plain textarea post sends CRLF; it counts once against the limit."""
    note = "a\r\nb" + "c" * (NOTE_MAX - 3)

    first_version(tech, made=recipe(base="MS", note=note))

    assert version_row(CODE, 1)[2] == note.replace("\r\n", "\n")


@pytest.mark.parametrize(
    ("field", "rule"),
    [
        ("base", "recipe_base_too_long"),
        ("note", "recipe_note_too_long"),
        ("reason", "recipe_reason_too_long"),
    ],
)
def test_g4_a_huge_text_is_refused_before_it_is_normalised(
    tech: User, monkeypatch: pytest.MonkeyPatch, field: str, rule: str
) -> None:
    """Normalising a long run of accent marks takes quadratic time."""

    def short_only(form: str, text: str) -> str:
        assert len(text) <= NOTE_MAX, "normalised before the length check"
        return text

    # The module's own name only: pytest itself normalises text.
    monkeypatch.setattr(labels, "unicodedata", SimpleNamespace(normalize=short_only))
    huge = "a" + "\u0301\u0316" * 20_000
    parts = {"base": "", "note": "", "reason": "Why"} | {field: huge}
    made = recipe(line("cmp_ba", "1"), base=parts["base"], note=parts["note"])

    with nothing_written(), refused(rule):
        save_version(tech, CODE, made, reason=parts["reason"], based_on=None)


@pytest.mark.parametrize(
    ("lines", "row"),
    [
        ((line("cmp_ba", "1"), line("cmp_naa", "")), 1),
        ((line("cmp_ba", "1"), line("cmp_naa", "0")), 1),
        ((line("cmp_ba", "1"), line("cmp_naa", "1"), line("cmp_ba", "2")), 2),
        ((line("cmp_ba", "1"), line("cmp_nope", "1")), 1),
    ],
    ids=["incomplete", "amount", "repeated", "unknown"],
)
def test_g4_a_row_refusal_names_the_row(
    tech: User, lines: tuple[services.Line, ...], row: int
) -> None:
    with pytest.raises(Refused) as caught:
        first_version(tech, made=recipe(*lines))

    assert caught.value.row == row


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize(
    ("table", "code"), [(COMPONENTS, "cmp_ba"), (UNITS, MG_L)], ids=["part", "unit"]
)
def test_g4_an_item_switched_off_during_a_save_is_not_used(
    table: str, code: str
) -> None:
    restore_media_rows()
    tech = make_staff("tech_a", "tech")
    off_but_open = threading.Event()

    def switch_off_slowly() -> None:
        try:
            with transaction.atomic():
                switch_item_off(table, code)
                off_but_open.set()
                time.sleep(1)
        finally:
            connection.close()

    thread = threading.Thread(target=switch_off_slowly)
    thread.start()
    try:
        assert off_but_open.wait(5)
        with refused("recipe_item_off"):
            first_version(tech, made=recipe(line("cmp_ba", "1")))
    finally:
        thread.join()

    assert version_numbers(CODE) == []
