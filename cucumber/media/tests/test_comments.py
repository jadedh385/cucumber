"""U3.4b AC11–AC13, design F10–F13, §3.2, §4.2, §6: comments on a medium.

Through `post_comment` and `comments_of`, then through plain SQL so each
database rule is seen to hold without the service. Refusals are checked by
rule name, with nothing written.

Red until G3: `media_comments` doesn't exist and the service is a stub.
"""

import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta

import pytest
from django.contrib.auth.models import User
from django.core.management import call_command
from django.db import connection, transaction

from cucumber.accounts.services import anonymise
from cucumber.core import expected
from cucumber.core.refusals import message_for
from cucumber.core.tests.rows import (
    AppConnection,
    as_int,
    as_system,
    fetch_all,
    fetch_one,
    insert,
    refused_by,
    refused_for_app,
    run,
)
from cucumber.core.tests.stock import make_staff, not_allowed, refused
from cucumber.core.tests.trail import audit_mark, audit_rows_since, only_row
from cucumber.media.comments import (
    COMMENT_MAX,
    COMMENTS_PAGE,
    COMMENTS_PER_MINUTE,
    comments_of,
    post_comment,
)
from cucumber.media.tests.support import (
    COMMENTS,
    OTHER_RECIPE,
    VERSIONS,
    add_stock_items,
    count,
    first_version,
    is_committing,
    restore_media_rows,
    run_queued_checks,
    save_next,
)
from cucumber.references.tests.support import ARCHIVE_REASON

CODE = "M003"
committing = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def stock_items(request: pytest.FixtureRequest) -> None:
    if request.node.get_closest_marker("django_db") is None or is_committing(request):
        return  # a test without the database, or one that restores its own
    request.getfixturevalue("db")
    add_stock_items()


def comment_rows() -> list[tuple[object, ...]]:
    return fetch_all(f"SELECT * FROM {COMMENTS} ORDER BY id")  # noqa: S608


@contextmanager
def nothing_posted() -> Iterator[None]:
    """Inside, a post was refused: no comment and no audit row written."""
    mark = audit_mark()
    before = comment_rows()
    yield
    assert comment_rows() == before, "a comment was written"
    assert audit_rows_since(mark) == [], "an audit row was written"


def version_id(version_no: int, code: str = CODE) -> int:
    return as_int(
        fetch_one(
            f"SELECT id FROM {VERSIONS} WHERE media_code = %s"  # noqa: S608
            " AND version_no = %s",
            [code, version_no],
        )[0]
    )


def stored(comment: int) -> tuple[object, ...]:
    """(media_code, version_id, body, created_by, created at now())."""
    return fetch_one(
        f"SELECT media_code, version_id, body, created_by, created_at = now()"  # noqa: S608
        f" FROM {COMMENTS} WHERE id = %s",
        [comment],
    )


def raw_comment(by: int, body: str = "Browning at week 3", **values: object) -> int:
    with as_system():
        return as_int(
            insert(
                COMMENTS, {"media_code": CODE, "body": body, "created_by": by} | values
            )
        )


# --------------------------------------------------------- AC11: posted


@pytest.mark.django_db
@pytest.mark.parametrize("role", ["tech", "supervisor", "admin"])
def test_ac11_a_worker_s_comment_is_stored_with_author_time_and_version(
    request: pytest.FixtureRequest, tech: User, role: str
) -> None:
    worker: User = request.getfixturevalue(role)
    first_version(tech)

    comment = post_comment(worker, CODE, "Browning at week 3 in the P1 jars.")

    assert stored(comment) == (
        CODE,
        version_id(1),
        "Browning at week 3 in the P1 jars.",
        worker.pk,
        True,
    )


@pytest.mark.django_db
def test_ac11_the_version_is_the_one_current_when_posted(tech: User) -> None:
    first_version(tech)
    on_one = post_comment(tech, CODE, "On version 1")
    save_next(tech, OTHER_RECIPE, based_on=1)

    on_two = post_comment(tech, CODE, "On version 2")

    assert [each.version_no for each in comments_of(CODE)] == [2, 1]
    assert stored(on_one)[1] == version_id(1)
    assert stored(on_two)[1] == version_id(2)


@pytest.mark.django_db
def test_f10_a_medium_with_no_recipe_takes_a_comment_with_no_version(
    tech: User,
) -> None:
    comment = post_comment(tech, CODE, "Starting this medium next week")

    assert stored(comment)[1] is None
    assert [each.version_no for each in comments_of(CODE)] == [None]


@pytest.mark.django_db
def test_ac11_one_audit_row_names_the_author(tech: User) -> None:
    mark = audit_mark()

    comment = post_comment(tech, CODE, "Fine")

    row = only_row(mark, COMMENTS)
    assert (row.action, row.actor_id, row.row_pk) == ("insert", tech.pk, str(comment))


@pytest.mark.django_db
@pytest.mark.parametrize("role", ["read_only", "no_role"])
def test_ac12_read_only_cannot_post(request: pytest.FixtureRequest, role: str) -> None:
    person: User = request.getfixturevalue(role)

    with nothing_posted(), not_allowed():
        post_comment(person, CODE, "Hello")


@pytest.mark.django_db
def test_f13_a_switched_off_medium_takes_comments(tech: User) -> None:
    with as_system(ARCHIVE_REASON):
        run("UPDATE media_codes SET active = false WHERE code = %s", [CODE])

    post_comment(tech, CODE, "Dropped: too much browning")

    assert count(COMMENTS) == 1


@pytest.mark.django_db
@pytest.mark.parametrize("code", ["M999", "m003", "", "x" * 300])
def test_an_unknown_medium_is_refused(tech: User, code: str) -> None:
    with nothing_posted(), refused("list_item_unknown"):
        post_comment(tech, code, "Hello")


# ----------------------------------------------------------- the text (§6)


@pytest.mark.django_db
@pytest.mark.parametrize("body", ["", "   ", "\n\n", "\r\n \t"])
def test_a_blank_comment_is_refused(tech: User, body: str) -> None:
    with nothing_posted(), refused("comment_blank"):
        post_comment(tech, CODE, body)


@pytest.mark.django_db
def test_2000_characters_is_the_most(tech: User) -> None:
    post_comment(tech, CODE, "x" * COMMENT_MAX)

    with nothing_posted(), refused("comment_too_long"):
        post_comment(tech, CODE, "x" * (COMMENT_MAX + 1))
    with nothing_posted(), refused("comment_too_long"):
        post_comment(tech, CODE, "x" * 1_000_000)  # refused before tidying


@pytest.mark.django_db
def test_lines_are_kept_and_a_browser_s_crlf_is_one_newline(tech: User) -> None:
    comment = post_comment(tech, CODE, "  Week 3:\r\nbrowning\r\n\r\nWeek 4: fine  ")

    assert stored(comment)[2] == "Week 3:\nbrowning\n\nWeek 4: fine"


@pytest.mark.django_db
@pytest.mark.parametrize(
    "body",
    ["a\rb", "zero\u200bwidth", "bell\x07", "nul\x00"],
    ids=["cr", "zw", "bel", "nul"],
)
def test_a_hidden_or_control_character_is_refused(tech: User, body: str) -> None:
    with nothing_posted(), refused("comment_text_chars"):
        post_comment(tech, CODE, body)


@pytest.mark.parametrize(
    ("rule", "message"),
    [
        ("comment_blank", "Write something before posting."),
        ("comment_too_long", "A comment can be 2000 characters at most."),
        ("comment_text_chars", "That text has a character that can't be saved."),
        (
            "comment_too_fast",
            "You have posted a lot in the last minute. Wait a moment and try again.",
        ),
        (
            "comment_busy",
            "Someone is saving this recipe right now. Try again in a moment.",
        ),
    ],
)
def test_each_comment_rule_shows_its_design_message(rule: str, message: str) -> None:
    assert message_for(rule) == message


def test_the_database_s_body_rule_has_a_message_too() -> None:
    assert message_for("media_comments_body_valid") != message_for("no_such_rule")


# ------------------------------------------------- the posting limit (§4.2)


@pytest.mark.django_db
def test_ten_a_minute_then_wait(tech: User, supervisor: User) -> None:
    for number in range(COMMENTS_PER_MINUTE):
        post_comment(tech, CODE, f"Note {number}")

    with nothing_posted(), refused("comment_too_fast"):
        post_comment(tech, CODE, "One too many")
    post_comment(supervisor, CODE, "Someone else may")  # per person


@pytest.mark.django_db
def test_a_comment_over_a_minute_old_no_longer_counts(tech: User) -> None:
    for number in range(COMMENTS_PER_MINUTE):
        comment_posted_ago(tech.pk, f"Note {number}", seconds=61)

    post_comment(tech, CODE, "A minute later")

    assert count(COMMENTS) == COMMENTS_PER_MINUTE + 1


def comment_posted_ago(by: int, body: str, *, seconds: int) -> None:
    """Set-up: a comment with an older time, the insert rule (which sets the
    time) off for the insert only."""
    run_queued_checks()  # ALTER TABLE refuses while the table has any
    run(f"ALTER TABLE {COMMENTS} DISABLE TRIGGER {COMMENTS}_as_posted")
    try:
        with transaction.atomic():
            now = fetch_one("SELECT now()")[0]
            assert isinstance(now, datetime)
            raw_comment(by, body, created_at=now - timedelta(seconds=seconds))
            run_queued_checks()
    finally:
        run(f"ALTER TABLE {COMMENTS} ENABLE TRIGGER {COMMENTS}_as_posted")


@committing
def test_g4_the_posting_limit_holds_across_media() -> None:
    """Posts by one person on two media at once can't both be the tenth."""
    restore_media_rows()
    tech = make_staff("mali", "tech")
    for number in range(COMMENTS_PER_MINUTE - 1):
        post_comment(tech, CODE, f"Note {number}")
    posted = threading.Event()

    def post_slowly() -> None:
        try:
            with transaction.atomic():
                post_comment(tech, "M001", "The tenth")
                posted.set()
                time.sleep(1)
        finally:
            connection.close()

    thread = threading.Thread(target=post_slowly)
    thread.start()
    try:
        assert posted.wait(5)
        with refused("comment_too_fast"):
            post_comment(tech, CODE, "The eleventh")
    finally:
        thread.join()

    assert count(COMMENTS) == COMMENTS_PER_MINUTE


# ------------------------------------------------- AC12: reading, newest first


@pytest.mark.django_db
def test_ac12_newest_first_with_author_and_time(tech: User, supervisor: User) -> None:
    older = post_comment(tech, CODE, "First")
    newer = post_comment(supervisor, CODE, "Second")

    shown = list(comments_of(CODE))

    assert [(each.id, each.body) for each in shown] == [
        (newer, "Second"),
        (older, "First"),
    ]
    assert shown[0].posted_by == (supervisor.first_name or supervisor.email)
    assert shown[0].posted_at is not None


@pytest.mark.django_db
def test_ac12_only_this_medium_s_comments(tech: User) -> None:
    post_comment(tech, "M001", "Elsewhere")
    post_comment(tech, CODE, "Here")

    assert [each.body for each in comments_of(CODE)] == ["Here"]


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("number", "first_body"),
    [
        (1, "Note 59"),
        ("2", "Note 9"),
        ("x", "Note 59"),
        ("0", "Note 59"),
        ("--1", "Note 59"),
        ("²", "Note 59"),
        ("99", "Note 9"),
    ],
)
def test_ac12_fifty_a_page_and_a_bad_page_is_the_first_or_last(
    tech: User, number: int | str, first_body: str
) -> None:
    for note in range(60):
        raw_comment(tech.pk, f"Note {note}")

    shown = comments_of(CODE, page=number)

    assert COMMENTS_PAGE == 50
    assert shown.paginator.count == 60
    assert shown[0].body == first_body


# ---------------------------------------------------- AC13: anonymised (Q7)


@pytest.mark.django_db
def test_ac13_an_anonymised_author_shows_as_former_staff_and_the_text_stays(
    tech: User,
) -> None:
    author = make_staff("mali", "tech")
    post_comment(author, CODE, "Mali's note about the jars")

    anonymise(User.objects.get(pk=author.pk))

    [shown] = comments_of(CODE)
    assert shown.posted_by == f"Former staff #{author.pk}"
    assert shown.body == "Mali's note about the jars"


# ------------------------------------------- the database's own rules (§3.2)


@pytest.mark.django_db
@pytest.mark.parametrize("statement", ["UPDATE {t} SET body = 'x'", "DELETE FROM {t}"])
def test_ac11_a_comment_is_never_changed_or_deleted_even_by_the_owner(
    tech: User, statement: str
) -> None:
    raw_comment(tech.pk)

    with refused_by(f"{COMMENTS}_append_only"), as_system():
        run(statement.format(t=COMMENTS))


@pytest.mark.django_db
def test_f10_the_version_and_time_are_the_database_s(tech: User) -> None:
    first_version(tech)
    save_next(tech, OTHER_RECIPE, based_on=1)

    comment = raw_comment(
        tech.pk, version_id=version_id(1), created_at="2020-01-01T00:00:00Z"
    )

    assert stored(comment)[1] == version_id(2)
    assert stored(comment)[4] is True


@pytest.mark.django_db
def test_g4_a_comment_s_id_is_the_database_s(tech: User) -> None:
    """The id orders "newest first", and a comment can never be removed."""
    chosen = 900_000

    assert raw_comment(tech.pk, id=chosen) != chosen


@pytest.mark.django_db
@pytest.mark.parametrize(
    "body",
    ["", "   ", "\n\n", " leading", "trailing ", "x" * (COMMENT_MAX + 1)],
    ids=["empty", "spaces", "newlines", "leading", "trailing", "2001"],
)
def test_a_bad_body_is_refused_without_the_service(tech: User, body: str) -> None:
    with refused_by(f"{COMMENTS}_body_valid"):
        raw_comment(tech.pk, body)


@pytest.mark.django_db
def test_2000_characters_pass_the_database_too(tech: User) -> None:
    raw_comment(tech.pk, "é" * COMMENT_MAX)

    assert count(COMMENTS) == 1


@pytest.mark.django_db
def test_a_comment_with_nobody_named_is_refused(tech: User) -> None:
    with refused_by("audit_actor_required"):
        insert(COMMENTS, {"media_code": CODE, "body": "x", "created_by": tech.pk})


@pytest.mark.django_db
def test_a_version_belongs_to_its_own_code() -> None:
    """The composite key (version, code) against versions (§3.2)."""
    names = {
        row[0]
        for row in fetch_all(
            "SELECT conname FROM pg_constraint WHERE conrelid = %s::regclass",
            [COMMENTS],
        )
    }

    assert "media_comments_version_same_code" in names


@pytest.mark.django_db
def test_the_app_may_add_and_read_comments_only() -> None:
    held = {
        privilege
        for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE")
        if fetch_one(
            "SELECT has_table_privilege('cucumber_app', %s, %s)", [COMMENTS, privilege]
        )[0]
    }

    assert held == {"SELECT", "INSERT"}


def test_the_deploy_guards_know_the_comment_protections() -> None:
    assert COMMENTS in expected.APPEND_ONLY_BY
    assert {
        f"{COMMENTS}_append_only",
        f"{COMMENTS}_audit",
        f"{COMMENTS}_truncate_noticed",
        f"{COMMENTS}_as_posted",
    } <= set(expected.TRIGGERS)
    assert "cucumber_media_comment_as_posted" in expected.FUNCTIONS
    assert expected.PRIVILEGES[COMMENTS][0] == expected.ADD


@committing
def test_the_app_user_cannot_change_a_comment_either(app_db: AppConnection) -> None:
    restore_media_rows()
    raw_comment(make_staff("mali", "tech").pk)

    refused_for_app(app_db, f"UPDATE {COMMENTS} SET body = 'x'")  # noqa: S608
    refused_for_app(app_db, f"DELETE FROM {COMMENTS}")  # noqa: S608


# ------------------------------------------------- a comment and a save cross


@committing
def test_f10_a_comment_posted_during_a_save_waits_and_names_the_new_version() -> None:
    """The comment takes the code's row lock, as a save does: under READ
    COMMITTED it waits, then sees the committed version (database review)."""
    restore_media_rows()
    by = make_staff("mali", "tech").pk
    with as_system():
        insert(VERSIONS, {"media_code": CODE, "version_no": 1, "reason": "x",
                          "created_by": by})  # fmt: skip
    saving = threading.Event()

    def save_slowly() -> None:
        try:
            with transaction.atomic(), as_system():
                insert(VERSIONS, {"media_code": CODE, "version_no": 2, "reason": "y",
                                  "created_by": by})  # fmt: skip
                saving.set()
                time.sleep(1)
        finally:
            connection.close()

    thread = threading.Thread(target=save_slowly)
    thread.start()
    try:
        assert saving.wait(5)
        comment = raw_comment(by)
    finally:
        thread.join()

    assert stored(comment)[1] == version_id(2)


@committing
def test_a_post_waits_no_longer_than_5_seconds_for_a_save() -> None:
    restore_media_rows()
    tech = make_staff("mali", "tech")
    locked = threading.Event()
    done = threading.Event()

    def hold_the_code() -> None:
        try:
            with transaction.atomic():
                run(
                    "SELECT 1 FROM media_codes WHERE code = %s FOR NO KEY UPDATE",
                    [CODE],
                )
                locked.set()
                done.wait(10)
        finally:
            connection.close()

    thread = threading.Thread(target=hold_the_code)
    thread.start()
    try:
        assert locked.wait(5)
        started = time.monotonic()
        with refused("comment_busy"):
            post_comment(tech, CODE, "Waiting")
        assert time.monotonic() - started < 8
    finally:
        done.set()
        thread.join()

    assert count(COMMENTS) == 0


# ----------------------------------------------------------- the undo (§3.2)


@pytest.fixture
def forward_again(transactional_db: None) -> Iterator[None]:
    try:
        yield
    finally:
        call_command("migrate", verbosity=0)


@committing
@pytest.mark.usefixtures("forward_again")
def test_media_0003_undo_refuses_while_a_comment_exists() -> None:
    restore_media_rows()
    raw_comment(make_staff("mali", "tech").pk)

    with pytest.raises(RuntimeError):
        call_command("migrate", "media", "0002", verbosity=0)

    assert count(COMMENTS) == 1


@committing
@pytest.mark.usefixtures("forward_again")
def test_media_0003_undoes_and_redoes_with_no_comments() -> None:
    call_command("migrate", "media", "0002", verbosity=0)
    call_command("migrate", "media", verbosity=0)

    assert count(COMMENTS) == 0
