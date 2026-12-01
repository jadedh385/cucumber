"""U3.4b AC19, design F1, F2, F14, F16, §3.1, §3.3, §4.1, §6: the "in use from"
date of a recipe version.

Through the service: a first version always takes today; a later one defaults
to today and may go back 7 days, never before the current version's date.
Through plain SQL: the same rules held by the database. Through the
migrations: the backfill of existing versions and its undo.

Red until G3: no `in_use_from` column, `save_version` ignores the date, no
`media 0002`.
"""

from collections.abc import Iterator
from datetime import UTC, date, datetime, time, timedelta

import pytest
import time_machine
from django.contrib.auth.models import User
from django.core.management import call_command

from cucumber.core import db_rules, expected
from cucumber.core.dates import bangkok_today
from cucumber.core.refusals import Refused, message_for
from cucumber.core.tests.rows import (
    as_int,
    as_system,
    fetch_all,
    fetch_one,
    insert,
    refused_by,
    run,
)
from cucumber.core.tests.stock import make_staff, refused
from cucumber.core.tests.trail import audit_mark, audit_rows_since, system_id
from cucumber.media.reading import current_recipe, versions_of
from cucumber.media.services import save_version
from cucumber.media.tests.support import (
    MS_WITH_BA,
    VERSIONS,
    add_stock_items,
    count,
    dated_version,
    days_back,
    first_version,
    in_use_dates,
    is_committing,
    line,
    nothing_written,
    recipe,
    restore_media_rows,
    save_next,
)

CODE = "M003"
OTHER = recipe(line("cmp_ba", "0.7"))
committing = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def stock_items(request: pytest.FixtureRequest) -> None:
    """The stock items; a committing test restores its own after the flush."""
    if request.node.get_closest_marker("django_db") is None or is_committing(request):
        return  # a test without the database, or one that restores its own
    request.getfixturevalue("db")
    add_stock_items()


@pytest.fixture
def author(db: None) -> User:
    return make_staff("mali", "tech")


def shown_date(day: date) -> str:
    """A date as the pages and messages write it, e.g. `24 Nov 2026`."""
    return f"{day.day} {day:%b %Y}"


def raw_version(by: int, version_no: int, **values: object) -> int:
    """One version row in plain SQL, as System; returns its id."""
    row = {
        "media_code": CODE,
        "version_no": version_no,
        "reason": "Why",
        "created_by": by,
    } | values
    with as_system():
        return as_int(insert(VERSIONS, row))


# ------------------------------------------------ through the service (AC19)


@pytest.mark.django_db
def test_ac19_a_first_version_always_takes_today(author: User) -> None:
    """Even when an earlier date is posted (§4.1)."""
    save_version(
        author, CODE, MS_WITH_BA, reason="First", based_on=None,
        in_use_from=str(days_back(3)),
    )  # fmt: skip

    assert in_use_dates(CODE) == [(1, bangkok_today())]


@pytest.mark.django_db
@pytest.mark.parametrize("posted", [None, ""])
def test_ac19_a_later_version_defaults_to_today(
    author: User, posted: str | None
) -> None:
    dated_version(author.pk, 1, days_back(10))

    save_next(author, OTHER, based_on=1, in_use_from=posted)

    assert in_use_dates(CODE) == [(1, days_back(10)), (2, bangkok_today())]


@pytest.mark.django_db
@pytest.mark.parametrize("back", [0, 1, 7])
def test_ac19_a_later_version_may_go_back_up_to_7_days(author: User, back: int) -> None:
    dated_version(author.pk, 1, days_back(10))

    save_next(author, OTHER, based_on=1, in_use_from=str(days_back(back)))

    assert in_use_dates(CODE)[-1] == (2, days_back(back))


@pytest.mark.django_db
def test_ac19_8_days_back_is_refused_and_names_the_earliest_day(author: User) -> None:
    dated_version(author.pk, 1, days_back(10))

    with nothing_written(), pytest.raises(Refused) as caught:
        save_next(author, OTHER, based_on=1, in_use_from=str(days_back(8)))

    assert caught.value.rule == "recipe_in_use_too_early"
    assert caught.value.message == (
        f"The in-use date can be from {shown_date(days_back(7))} to today."
    )


@pytest.mark.django_db
def test_ac19_never_before_the_current_version_s_date(author: User) -> None:
    dated_version(author.pk, 1, days_back(2))

    with nothing_written(), pytest.raises(Refused) as caught:
        save_next(author, OTHER, based_on=1, in_use_from=str(days_back(3)))

    assert caught.value.rule == "recipe_in_use_too_early"
    assert caught.value.message == (
        f"The in-use date can be from {shown_date(days_back(2))} to today."
    )


@pytest.mark.django_db
def test_q1_the_same_day_as_the_current_version_is_allowed(author: User) -> None:
    dated_version(author.pk, 1, days_back(2))

    save_next(author, OTHER, based_on=1, in_use_from=str(days_back(2)))

    assert in_use_dates(CODE) == [(1, days_back(2)), (2, days_back(2))]


@pytest.mark.django_db
def test_ac19_a_date_after_today_is_refused(author: User) -> None:
    first_version(author)
    tomorrow = bangkok_today() + timedelta(days=1)

    with nothing_written(), refused("recipe_in_use_future"):
        save_next(author, OTHER, based_on=1, in_use_from=str(tomorrow))


@pytest.mark.django_db
@pytest.mark.parametrize(
    "posted",
    ["yesterday", "2026-13-01", "01/12/2026", "2026-1-1x", "２０２６-１２-０１"],
)
def test_a_date_that_is_not_a_date_is_refused(author: User, posted: str) -> None:
    first_version(author)

    with nothing_written(), refused("recipe_in_use_invalid"):
        save_next(author, OTHER, based_on=1, in_use_from=posted)


@pytest.mark.django_db
def test_f14_a_save_that_changes_only_the_date_is_nothing_changed(
    author: User,
) -> None:
    """A date is moved by saving a new version with a change (U3.4a F11)."""
    dated_version(author.pk, 1, days_back(3))  # base "MS 1", no pH, no rows

    with nothing_written(), refused("recipe_nothing_changed"):
        save_next(
            author,
            recipe(base="MS 1", ph=""),
            based_on=1,
            in_use_from=str(days_back(1)),
        )


@pytest.mark.django_db
def test_f16_today_is_the_database_s_not_the_app_s(author: User) -> None:
    """The app's clock a day ahead can't let tomorrow through (a save across
    Bangkok midnight during a release)."""
    first_version(author)
    tomorrow = bangkok_today() + timedelta(days=1)

    with time_machine.travel(datetime.now(UTC) + timedelta(days=1), tick=False):
        with nothing_written(), refused("recipe_in_use_future"):
            save_next(author, OTHER, based_on=1, in_use_from=str(tomorrow))


@pytest.mark.django_db
def test_ac19_the_readers_give_each_version_s_in_use_date(author: User) -> None:
    dated_version(author.pk, 1, days_back(5))
    save_next(author, OTHER, based_on=1, in_use_from=str(days_back(1)))

    current = current_recipe(CODE)

    assert current is not None
    assert current.in_use_from == days_back(1)  # type: ignore[attr-defined]
    assert [each.in_use_from for each in versions_of(CODE)] == [  # type: ignore[attr-defined]
        days_back(1),
        days_back(5),
    ]


@pytest.mark.parametrize(
    ("rule", "message"),
    [
        ("recipe_in_use_invalid", "Enter the date as day, month and year."),
        ("recipe_in_use_future", "The in-use date can't be after today."),
    ],
)
def test_each_in_use_rule_shows_its_design_message(rule: str, message: str) -> None:
    assert message_for(rule) == message


@pytest.mark.parametrize(
    "rule",
    ["media_recipe_versions_in_use_window", "media_recipe_versions_in_use_order"],
)
def test_the_database_rules_have_a_message_too(rule: str) -> None:
    """§6: a refusal by the database is never the Internal message."""
    assert message_for(rule) != message_for("no_such_rule")


# ------------------------------------------- the database's own rules (§3.3)


@pytest.mark.django_db
def test_ac19_the_database_gives_a_first_version_today(author: User) -> None:
    raw_version(author.pk, 1, in_use_from=days_back(3))

    assert in_use_dates(CODE) == [(1, bangkok_today())]


@pytest.mark.django_db
def test_f16_a_version_sent_without_a_date_gets_today(author: User) -> None:
    """Old code during the release saves without the column."""
    dated_version(author.pk, 1, days_back(10))

    raw_version(author.pk, 2)

    assert in_use_dates(CODE)[-1] == (2, bangkok_today())


@pytest.mark.django_db
def test_a_date_before_the_previous_version_s_is_refused(author: User) -> None:
    dated_version(author.pk, 1, days_back(2))

    with refused_by(f"{VERSIONS}_in_use_order"):
        raw_version(author.pk, 2, in_use_from=days_back(3))


@pytest.mark.django_db
def test_q1_the_database_takes_two_versions_on_one_day(author: User) -> None:
    dated_version(author.pk, 1, days_back(2))

    raw_version(author.pk, 2, in_use_from=days_back(2))

    assert count(VERSIONS) == 2


@pytest.mark.django_db
@pytest.mark.parametrize("day", [-8, 1], ids=["8 days back", "tomorrow"])
def test_the_7_day_window_holds_without_the_service(author: User, day: int) -> None:
    dated_version(author.pk, 1, days_back(30))

    with refused_by(f"{VERSIONS}_in_use_window"):
        raw_version(author.pk, 2, in_use_from=bangkok_today() + timedelta(days=day))


@pytest.mark.django_db
def test_an_in_use_date_is_never_changed(author: User) -> None:
    dated_version(author.pk, 1, days_back(2))

    with refused_by(f"{VERSIONS}_append_only"), as_system():
        run(f"UPDATE {VERSIONS} SET in_use_from = in_use_from - 1")  # noqa: S608


# ------------------------------------------------------- the guards (§3.1)


MEDIA_0002 = "media.0002_in_use_from"


def test_the_deploy_guards_know_the_new_version_rule() -> None:
    """`media 0002` replaces the in-order function; `0001` keeps the frozen
    U3.4a body, so a database at `0001` still saves (database review, HIGH)."""
    function, migration = expected.FUNCTIONS["cucumber_recipe_version_in_order"]

    assert migration == MEDIA_0002
    assert function.md5 != "819163b05daad6bbc215e9a475304cfc"
    assert db_rules.U34_IN_ORDER_BODY_V1 != db_rules.U34_IN_ORDER_BODY  # type: ignore[attr-defined]


def test_the_frozen_body_is_the_one_u3_4a_released() -> None:
    import hashlib

    frozen = db_rules.U34_IN_ORDER_BODY_V1  # type: ignore[attr-defined]

    assert hashlib.md5(frozen.encode()).hexdigest() == (  # noqa: S324 (a fingerprint)
        "819163b05daad6bbc215e9a475304cfc"
    )


# ------------------------------------------------------ the backfill (F1)


@pytest.fixture
def forward_again(transactional_db: None) -> Iterator[None]:
    try:
        yield
    finally:
        run(f"ALTER TABLE {VERSIONS} ENABLE TRIGGER USER")
        call_command("migrate", verbosity=0)


def saved_at(by: int, version_no: int, when: datetime) -> None:
    """At `media 0001`: a version saved at `when` (the in-order rule, which
    sets the time, off for the insert)."""
    run(f"ALTER TABLE {VERSIONS} DISABLE TRIGGER {VERSIONS}_in_order")
    try:
        raw_version(by, version_no, created_at=when)
    finally:
        run(f"ALTER TABLE {VERSIONS} ENABLE TRIGGER {VERSIONS}_in_order")


def has_column() -> bool:
    return bool(
        fetch_all(
            "SELECT 1 FROM information_schema.columns"
            " WHERE table_name = %s AND column_name = 'in_use_from'",
            [VERSIONS],
        )
    )


def trigger_state(name: str) -> str:
    return str(
        fetch_one("SELECT tgenabled FROM pg_trigger WHERE tgname = %s", [name])[0]
    )


@committing
@pytest.mark.usefixtures("forward_again")
def test_f1_each_existing_version_gets_its_bangkok_save_date() -> None:
    """23:30 UTC is 06:30 the next day in Bangkok."""
    restore_media_rows()
    by = make_staff("mali", "tech").pk
    day = days_back(20)
    call_command("migrate", "media", "0001", verbosity=0)
    saved_at(by, 1, datetime.combine(day, time(12), tzinfo=UTC))
    saved_at(by, 2, datetime.combine(day, time(23, 30), tzinfo=UTC))
    mark = audit_mark()

    call_command("migrate", "media", verbosity=0)

    assert in_use_dates(CODE) == [(1, day), (2, day + timedelta(days=1))]
    rows = audit_rows_since(mark, VERSIONS)
    assert [(row.action, row.actor_id, row.via) for row in rows] == [
        ("update", system_id(), "migration")
    ] * 2
    assert {row.after["in_use_from"] for row in rows if row.after} == {
        str(day),
        str(day + timedelta(days=1)),
    }
    assert trigger_state(f"{VERSIONS}_append_only") == "O"


@committing
@pytest.mark.usefixtures("forward_again")
def test_f1_the_backfill_refuses_if_another_protection_is_off() -> None:
    restore_media_rows()
    call_command("migrate", "media", "0001", verbosity=0)
    run(f"ALTER TABLE {VERSIONS} DISABLE TRIGGER {VERSIONS}_audit")

    with pytest.raises(RuntimeError):
        call_command("migrate", "media", verbosity=0)

    assert not has_column()


@committing
@pytest.mark.usefixtures("forward_again")
def test_a_database_at_media_0001_still_saves_a_version() -> None:
    """The frozen U3.4a body: `0001` never reads a column `0002` adds."""
    restore_media_rows()
    call_command("migrate", "media", "0001", verbosity=0)

    raw_version(make_staff("mali", "tech").pk, 1)

    assert count(VERSIONS) == 1
    assert not has_column()


@committing
@pytest.mark.usefixtures("forward_again")
def test_the_undo_refuses_after_a_back_dated_version() -> None:
    """A chosen date is history; dropping it is not an undo (§3.1)."""
    restore_media_rows()
    by = make_staff("mali", "tech").pk
    dated_version(by, 1, days_back(5))
    raw_version(by, 2, in_use_from=days_back(1))  # saved today, in use from yesterday

    with pytest.raises(RuntimeError):
        call_command("migrate", "media", "0001", verbosity=0)

    assert has_column()
    assert in_use_dates(CODE)[-1] == (2, days_back(1))


@committing
@pytest.mark.usefixtures("forward_again")
def test_the_undo_and_redo_keep_dates_that_can_be_worked_out_again() -> None:
    restore_media_rows()
    by = make_staff("mali", "tech").pk
    dated_version(by, 1, days_back(5))
    call_command("migrate", "media", "0003", verbosity=0)  # comments empty

    call_command("migrate", "media", "0001", verbosity=0)
    assert not has_column()
    call_command("migrate", "media", verbosity=0)

    assert in_use_dates(CODE) == [(1, days_back(5))]
