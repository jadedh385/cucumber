"""U3.4a AC2, AC4, AC6, AC7, design §3: what the database keeps itself.

Rows are written with plain SQL, not the service, so each rule is seen to
hold even when the app's checks are skipped. Each refusal is checked by its
rule name. Red until G3: the tables, triggers and grants don't exist.

Constraint names (design §3.1, named at G2, see §13):
`media_recipe_versions_target_ph_valid`, `…_base_medium_valid`,
`…_reason_valid`, `…_note_valid`; `media_recipe_lines_amount_valid`,
`…_component_unique`, `…_position_unique`.
"""

import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from django.core.management import call_command
from django.db import connection, transaction

from cucumber.core import expected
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
from cucumber.core.tests.stock import make_staff
from cucumber.core.tests.trail import audit_mark, only_row
from cucumber.media.tests.support import (
    COMPONENTS,
    EXISTING_CODES,
    G_L,
    LINES,
    MEDIA_TABLES,
    MG_L,
    STOCK_COMPONENTS,
    UNITS,
    VERSIONS,
    add_stock_items,
    count,
    restore_media_rows,
)

CODE = "M003"
committing = pytest.mark.django_db(transaction=True)


def a_version(by: int, version_no: int = 1, **values: object) -> int:
    """One version row, as System; returns its id."""
    row = {
        "media_code": CODE,
        "version_no": version_no,
        "base_medium": "MS",
        "reason": "Why",
        "created_by": by,
    } | values
    with as_system():
        return as_int(insert(VERSIONS, row))


def a_line(version_id: int, position: int = 1, **values: object) -> int:
    row = {
        "version_id": version_id,
        "position": position,
        "component": "cmp_ba",
        "amount": "0.5",
        "unit": MG_L,
    } | values
    return as_int(insert(LINES, row))


@pytest.fixture
def author(db: None) -> int:
    add_stock_items()
    return make_staff("mali", "tech").pk


# ----------------------------------------------- AC2: append-only, both tables


@pytest.mark.django_db
@pytest.mark.parametrize("statement", ["UPDATE {t} SET {c} = {c}", "DELETE FROM {t}"])
def test_ac2_a_version_is_never_changed_or_deleted_even_by_the_owner(
    author: int, statement: str
) -> None:
    a_version(author)

    with refused_by(f"{VERSIONS}_append_only"), as_system():
        run(statement.format(t=VERSIONS, c="reason"))


@pytest.mark.django_db
@pytest.mark.parametrize("statement", ["UPDATE {t} SET {c} = {c}", "DELETE FROM {t}"])
def test_ac2_a_line_is_never_changed_or_deleted_even_by_the_owner(
    author: int, statement: str
) -> None:
    a_line(a_version(author))

    with refused_by(f"{LINES}_append_only"):
        run(statement.format(t=LINES, c="amount"))


# ------------------------------------------------- AC4: numbered by the app


@pytest.mark.django_db
def test_ac4_versions_follow_1_2_3(author: int) -> None:
    a_version(author, 1)
    a_version(author, 2)

    assert fetch_all(
        f"SELECT version_no FROM {VERSIONS} ORDER BY 1"  # noqa: S608
    ) == [(1,), (2,)]


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("before", "number"),
    [([], 0), ([], 2), ([1], 1), ([1], 3), ([1, 2], 2)],
    ids=["zero", "skip first", "repeat", "skip", "stale"],
)
def test_f3_a_number_out_of_order_is_refused_never_changed(
    author: int, before: list[int], number: int
) -> None:
    for earlier in before:
        a_version(author, earlier)

    with refused_by(f"{VERSIONS}_in_order"):
        a_version(author, number)


@pytest.mark.django_db
def test_f3_each_code_counts_on_its_own(author: int) -> None:
    a_version(author, 1)

    a_version(author, 1, media_code="M001")


# ----------------------------------- a line joins only its own new version


@committing
def test_ac2_an_old_version_can_never_gain_a_line() -> None:
    """`media_recipe_lines_with_version`: the version's `created_at` must be
    this transaction's `now()` (review: security 1, database 1)."""
    restore_media_rows()
    version = a_version(make_staff("mali", "tech").pk)  # committed

    with refused_by(f"{LINES}_with_version"):
        a_line(version)


@pytest.mark.django_db
def test_a_line_joins_the_version_saved_in_its_own_transaction(author: int) -> None:
    a_line(a_version(author))

    assert count(LINES) == 1


# --------------------------------------------------------------- the checks


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("values", "rule"),
    [
        ({"target_ph": "14.1"}, "target_ph_valid"),
        ({"target_ph": "-0.1"}, "target_ph_valid"),
        ({"base_medium": " MS"}, "base_medium_valid"),
        ({"base_medium": "x" * 101}, "base_medium_valid"),
        ({"reason": ""}, "reason_valid"),
        ({"reason": " Why"}, "reason_valid"),
        ({"reason": "x" * 501}, "reason_valid"),
        ({"note": "x" * 1001}, "note_valid"),
    ],
)
def test_a_version_out_of_bounds_is_refused(
    author: int, values: dict[str, object], rule: str
) -> None:
    with refused_by(f"{VERSIONS}_{rule}"):
        a_version(author, 1, **values)


@pytest.mark.django_db
@pytest.mark.parametrize("amount", ["0", "-1", "999999.0001"])
def test_a_line_amount_out_of_bounds_is_refused(author: int, amount: str) -> None:
    with refused_by(f"{LINES}_amount_valid"):
        a_line(a_version(author), amount=amount)


@pytest.mark.django_db
def test_a_component_once_per_version_and_one_line_per_position(
    author: int,
) -> None:
    version = a_version(author)
    a_line(version, 1)

    with refused_by(f"{LINES}_component_unique"):
        a_line(version, 2, unit=G_L)
    with refused_by(f"{LINES}_position_unique"):
        a_line(version, 1, component="cmp_naa")


@pytest.mark.django_db
def test_the_defaults_and_the_save_time(author: int) -> None:
    version = a_version(author)

    assert fetch_one(
        f"SELECT base_medium, target_ph, note, created_at = now()"  # noqa: S608
        f" FROM {VERSIONS} WHERE id = %s",
        [version],
    ) == ("MS", None, "", True)


# --------------------------------------------- AC10: audited; lines are not


@pytest.mark.django_db
def test_ac10_a_version_with_nobody_named_is_refused(author: int) -> None:
    with refused_by("audit_actor_required"):
        insert(
            VERSIONS,
            {"media_code": CODE, "version_no": 1, "reason": "x", "created_by": author},
        )


@pytest.mark.django_db
def test_f10_a_version_writes_one_audit_row(author: int) -> None:
    mark = audit_mark()

    a_version(author)

    assert only_row(mark, VERSIONS).action == "insert"


# ---------------------------------------- the two lists, like sale_channels


@pytest.mark.django_db
@pytest.mark.parametrize("table", [COMPONENTS, UNITS])
@pytest.mark.parametrize(
    ("values", "rule"),
    [
        ({"code": "Cmp_x", "label": "X"}, "code_format"),
        ({"code": "c", "label": "X"}, "code_format"),
        ({"code": "cmp_x", "label": ""}, "label_valid"),
        ({"code": "cmp_x", "label": "a​b"}, "label_chars"),
    ],
)
def test_a_bad_item_is_refused_by_its_list_rule(
    table: str, values: dict[str, object], rule: str
) -> None:
    with refused_by(f"{table}_{rule}"), as_system():
        insert(table, values, "code")


@pytest.mark.django_db
@pytest.mark.parametrize("table", [COMPONENTS, UNITS])
def test_ac6a_the_same_name_in_another_case_is_refused(table: str) -> None:
    with as_system():
        insert(table, {"code": "cmp_one", "label": "Kinetin"}, "code")

    with refused_by(f"{table}_label_unique"), as_system():
        insert(table, {"code": "cmp_two", "label": "KINETIN"}, "code")


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("statement", "rule"),
    [
        ("DELETE FROM {t}", "no_delete"),
        ("UPDATE {t} SET code = 'cmp_new'", "code_rename"),
        ("UPDATE {t} SET active = false", "reason_required"),
    ],
)
@pytest.mark.parametrize("table", [COMPONENTS, UNITS])
def test_a_list_item_is_kept_named_and_switched_off_with_a_reason(
    author: int, table: str, statement: str, rule: str
) -> None:
    with refused_by(rule if rule == "reason_required" else f"{table}_{rule}"):
        with as_system():
            run(statement.format(t=table))


# ----------------------------------------------- the grants and the guards


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("table", "allowed"),
    [
        (VERSIONS, {"SELECT", "INSERT"}),
        (LINES, {"SELECT", "INSERT"}),
        (COMPONENTS, {"SELECT", "INSERT", "UPDATE"}),
        (UNITS, {"SELECT", "INSERT", "UPDATE"}),
    ],
)
def test_the_app_may_add_and_read_and_never_delete(
    table: str, allowed: set[str]
) -> None:
    held = {
        privilege
        for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE")
        if fetch_one(
            "SELECT has_table_privilege('cucumber_app', %s, %s)", [table, privilege]
        )[0]
    }

    assert held == allowed


def test_the_deploy_guards_know_the_new_protections() -> None:
    """`cucumber_check_guards` reads `core.expected`; its own tests then check
    each entry against the database."""
    assert {VERSIONS, LINES} <= set(expected.APPEND_ONLY_BY)
    assert {COMPONENTS, UNITS} <= set(expected.NO_DELETE_BY)
    assert {COMPONENTS, UNITS} <= set(expected.CODE_RENAME_BY)
    assert {
        f"{VERSIONS}_in_order",
        f"{LINES}_with_version",
        f"{VERSIONS}_audit",
        f"{COMPONENTS}_audit",
        f"{UNITS}_audit",
        f"{COMPONENTS}_reason_required",
        f"{UNITS}_reason_required",
        *(f"{table}_truncate_noticed" for table in MEDIA_TABLES),
    } <= set(expected.TRIGGERS)
    assert expected.PRIVILEGES[COMPONENTS][0] == expected.ADD_CHANGE
    assert expected.PRIVILEGES[VERSIONS][0] == expected.ADD


# ------------------------------------------------- AC6, AC7: nothing loaded


@pytest.mark.django_db
def test_ac6_no_recipe_component_or_unit_is_loaded() -> None:
    assert {table: count(table) for table in MEDIA_TABLES} == dict.fromkeys(
        MEDIA_TABLES, 0
    )


@pytest.mark.django_db
def test_ac7_the_seven_media_codes_are_as_they_were() -> None:
    """Labels are the codes, as references 0002 seeded them."""
    assert fetch_all("SELECT code, label, active FROM media_codes ORDER BY code") == [
        (code, code, True) for code in EXISTING_CODES
    ]


APPS = Path(__file__).resolve().parents[2]
NEW_MIGRATIONS = [
    APPS / "references" / "migrations" / "0013_media_lists.py",
    APPS / "references" / "migrations" / "0014_media_list_rules.py",
    APPS / "media" / "migrations" / "0001_recipes.py",
]


@pytest.mark.parametrize("path", NEW_MIGRATIONS, ids=lambda path: path.name)
def test_ac6_no_new_migration_inserts_a_row(path: Path) -> None:
    """No data migration (spec Q6): a guard may read, nothing is inserted."""
    if not path.exists():
        pytest.fail(f"Cannot find the migration {path.name} (U3.4a G3)")

    assert "INSERT INTO" not in path.read_text().upper()


# ---------------------------------------------- the undo refuses on data


@pytest.fixture
def forward_again(transactional_db: None) -> Iterator[None]:
    try:
        yield
    finally:
        call_command("migrate", verbosity=0)


@committing
@pytest.mark.usefixtures("forward_again")
def test_the_migrations_undo_and_redo_on_empty_tables() -> None:
    call_command("migrate", "references", "0012", verbosity=0)
    call_command("migrate", verbosity=0)

    assert count(VERSIONS) == 0


@committing
@pytest.mark.usefixtures("forward_again")
def test_media_0001_undo_refuses_while_a_version_exists() -> None:
    restore_media_rows()
    a_version(make_staff("mali", "tech").pk)

    with pytest.raises(RuntimeError):
        call_command("migrate", "media", "zero", verbosity=0)

    assert count(VERSIONS) == 1


@committing
@pytest.mark.usefixtures("forward_again")
def test_references_0013_undo_refuses_while_a_component_exists() -> None:
    add_stock_items()

    with pytest.raises(RuntimeError):
        call_command("migrate", "references", "0012", verbosity=0)

    assert count(COMPONENTS) == len(STOCK_COMPONENTS)


# -------------------------------------------------------- as the app (AC2)


@committing
def test_the_app_user_cannot_change_a_version_either(app_db: AppConnection) -> None:
    restore_media_rows()
    a_version(make_staff("mali", "tech").pk)

    refused_for_app(app_db, f"UPDATE {VERSIONS} SET reason = 'x'")  # noqa: S608
    refused_for_app(app_db, f"DELETE FROM {LINES}")  # noqa: S608


# ------------------------------------------------------------ G4 review fixes


@pytest.mark.django_db
def test_g4_the_database_sets_a_version_s_save_time(author: int) -> None:
    version = a_version(author, created_at="2020-01-01T00:00:00Z")

    assert fetch_one(
        f"SELECT created_at = now() FROM {VERSIONS} WHERE id = %s",  # noqa: S608
        [version],
    ) == (True,)


@pytest.mark.django_db(transaction=True)
def test_g4_a_version_save_lets_an_event_reference_the_medium() -> None:
    """`FOR NO KEY UPDATE`: a foreign-key check (`KEY SHARE`) is not held up."""
    restore_media_rows()
    by = make_staff("mali", "tech").pk
    answers: list[object] = []

    def key_share() -> None:
        try:
            with transaction.atomic():
                run("SET LOCAL lock_timeout = '1s'")
                answers.extend(
                    fetch_all(
                        "SELECT code FROM media_codes WHERE code = %s FOR KEY SHARE",
                        [CODE],
                    )
                )
        finally:
            connection.close()

    with transaction.atomic():
        a_version(by)
        thread = threading.Thread(target=key_share)
        thread.start()
        thread.join()

    assert answers == [(CODE,)]


@committing
@pytest.mark.usefixtures("forward_again")
def test_g4_media_undo_waits_for_a_recipe_being_saved() -> None:
    restore_media_rows()
    by = make_staff("mali", "tech").pk
    written = threading.Event()

    def save_slowly() -> None:
        try:
            with transaction.atomic():
                a_version(by)
                written.set()
                time.sleep(1)
        finally:
            connection.close()

    thread = threading.Thread(target=save_slowly)
    thread.start()
    try:
        assert written.wait(5)
        with pytest.raises(RuntimeError):
            call_command("migrate", "media", "zero", verbosity=0)
    finally:
        thread.join()

    assert count(VERSIONS) == 1


@committing
@pytest.mark.usefixtures("forward_again")
def test_g4_a_refused_references_undo_keeps_the_lists_protected() -> None:
    add_stock_items()
    guards = (
        "SELECT t.tgname FROM pg_trigger t WHERE t.tgrelid = %s::regclass"
        " AND NOT t.tgisinternal ORDER BY 1"
    )
    before = fetch_all(guards, [COMPONENTS])

    with pytest.raises(RuntimeError):
        call_command("migrate", "references", "0012", verbosity=0)

    assert before
    assert fetch_all(guards, [COMPONENTS]) == before
