"""U1.4a design §3, §9, §10: `references 0010`–`0012` and `events 0003_sale`,
forward and back, and their guards.

- `events 0003` refuses forward while a Contamination or Out has no reason,
  naming how many and which; it never changes data (§3.1 step 4).
- Its undo refuses while any `sale` exists, naming the count (step 5).
- `references 0012`'s undo refuses while an Admin-added channel exists or a
  seeded reason is used (§3.2).
- `sale_channels`' triggers are guarded under `references.0011` (U1.3 F3).

These tests migrate the test database itself, so they commit, and every app
is migrated forward again afterwards; append-only rows a test left behind are
truncated first, as the owner may. Each first looks the migration up by
name, so before G3 it stops on "Cannot find".
"""

import importlib
import re
from collections.abc import Iterator
from types import ModuleType

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from cucumber.core import guards
from cucumber.core.tests.rows import (
    as_system,
    fetch_all,
    insert,
    make_batch,
    make_event,
    make_plant,
    run,
)
from cucumber.core.tests.stock import make_staff, restore_reference_rows

EVENTS_0002 = "0002_rules"
EVENTS_0003 = "0003_sale"
REFERENCES_0009 = "0009_label_rules"
REFERENCES_0010 = "0010_sale_channels"
REFERENCES_0011 = "0011_sale_channel_rules"
REFERENCES_0012 = "0012_sale_channels_and_reasons_rows"
NEW_COLUMNS = {"sale_channel", "order_id"}
GUARDED = ["sale_channels_no_delete", "sale_channels_code_rename"]


def migration(app: str, name: str) -> ModuleType:
    try:
        return importlib.import_module(f"cucumber.{app}.migrations.{name}")
    except ModuleNotFoundError:
        pytest.fail(f"Cannot find a migration {app}.{name} (U1.4a G3)")


def migrate(app: str, name: str) -> None:
    call_command("migrate", app, name, verbosity=0)


@pytest.fixture
def forward_again(transactional_db: None) -> Iterator[None]:
    try:
        yield
    finally:
        run("SET CONSTRAINTS ALL IMMEDIATE")
        run("TRUNCATE events CASCADE")  # a reasonless row would stop 0003
        call_command("migrate", verbosity=0)


def columns(table: str) -> set[str]:
    rows = fetch_all(
        "SELECT column_name FROM information_schema.columns WHERE table_name = %s",
        [table],
    )
    return {str(row[0]) for row in rows}


def is_applied(app: str, name: str) -> bool:
    return bool(
        fetch_all(
            "SELECT 1 FROM django_migrations WHERE app = %s AND name = %s",
            [app, name],
        )
    )


def has_table(table: str) -> bool:
    return bool(fetch_all("SELECT to_regclass(%s)", [table])[0][0])


def a_batch() -> tuple[int, int]:
    """(batch, maker): a batch to hang events on, after the flush's set-up."""
    restore_reference_rows()
    maker = make_staff("maker", "tech").pk
    return make_batch(make_plant(maker), maker), maker


def says_count(error: BaseException, count: int) -> bool:
    return bool(re.search(rf"(?<![\w.]){count}(?![\w.])", str(error)))


# ------------------------------------------- the committing tests' own seeds
@pytest.mark.usefixtures("forward_again")
def test_s3_3_restoring_the_reference_rows_seeds_the_new_reasons_and_channels() -> None:
    """A committing test's flush empties them; `insert_reference_rows` puts
    them back, so tests that log a Contamination, Out or Sale can run."""
    restore_reference_rows()

    reasons = fetch_all(
        "SELECT applies_to FROM reasons WHERE applies_to IN ('contamination', 'out')"
    )
    channels = fetch_all("SELECT code FROM sale_channels")
    assert {str(row[0]) for row in reasons} == {"contamination", "out"}
    assert "shopify" in {str(row[0]) for row in channels}


# ----------------------------------------------------------- events 0003
@pytest.mark.usefixtures("forward_again")
def test_0003_forward_on_an_empty_table_adds_nullable_columns() -> None:
    migration("events", EVENTS_0003)
    migrate("events", EVENTS_0002)
    assert not columns("events") & NEW_COLUMNS

    migrate("events", EVENTS_0003)

    assert columns("events") >= NEW_COLUMNS
    nullable = fetch_all(
        "SELECT column_name FROM information_schema.columns"
        " WHERE table_name = 'events' AND is_nullable = 'YES'"
        " AND column_name = ANY(%s)",
        [sorted(NEW_COLUMNS)],
    )
    assert {str(row[0]) for row in nullable} == NEW_COLUMNS


@pytest.mark.usefixtures("forward_again")
def test_0003_forward_with_rows_that_fit() -> None:
    migration("events", EVENTS_0003)
    migrate("events", EVENTS_0002)
    batch, maker = a_batch()
    make_event(batch, maker, "count", counted_qty=3)
    make_event(batch, maker, "loss", reason="loss", qty_out=1)

    migrate("events", EVENTS_0003)

    assert is_applied("events", EVENTS_0003)


@pytest.mark.usefixtures("forward_again")
@pytest.mark.parametrize("action", ["contamination", "out"])
def test_0003_forward_refuses_a_reasonless_entry_naming_it(action: str) -> None:
    migration("events", EVENTS_0003)
    migrate("events", EVENTS_0002)
    batch, maker = a_batch()
    first = make_event(batch, maker, action, qty_out=1)
    second = make_event(batch, maker, action, qty_out=1)

    with pytest.raises(RuntimeError) as caught:
        migrate("events", EVENTS_0003)

    assert says_count(caught.value, 2), caught.value
    assert str(first) in str(caught.value) and str(second) in str(caught.value)
    assert not is_applied("events", EVENTS_0003)
    assert not columns("events") & NEW_COLUMNS
    assert len(fetch_all("SELECT 1 FROM events WHERE reason_code IS NULL")) == 2


@pytest.mark.usefixtures("forward_again")
def test_0003_the_refusal_gives_a_runbook_that_works() -> None:
    """G4 H1: an UPDATE is blocked by `events_append_only`, so the message
    carries the steps that do work; run as written, they let 0003 through."""
    migration("events", EVENTS_0003)
    migrate("events", EVENTS_0002)
    batch, maker = a_batch()
    make_event(batch, maker, "contamination", qty_out=1)
    make_event(batch, maker, "out", qty_out=1)

    with pytest.raises(RuntimeError) as caught:
        migrate("events", EVENTS_0003)
    runbook = str(caught.value).split("owner: ", 1)[1].split(" Then run", 1)[0]
    with as_system():  # production has these two from references 0012
        run("""
            INSERT INTO reasons (code, label, applies_to, active)
                VALUES ('contamination_unknown', 'Unknown', 'contamination', true),
                       ('out_other', 'Other', 'out', true)
                ON CONFLICT DO NOTHING
        """)
    run("SET CONSTRAINTS ALL IMMEDIATE")  # no deferred checks pending, as in production
    run(runbook)

    migrate("events", EVENTS_0003)
    assert columns("events") >= NEW_COLUMNS
    assert not fetch_all("SELECT 1 FROM events WHERE reason_code IS NULL")
    assert fetch_all("SELECT 1 FROM pg_trigger WHERE tgname = 'events_append_only'")


@pytest.mark.usefixtures("forward_again")
def test_0003_undo_and_redo_on_clean_data() -> None:
    migration("events", EVENTS_0003)
    batch, maker = a_batch()
    make_event(batch, maker, "out", reason="out", qty_out=1)

    migrate("events", EVENTS_0002)
    assert not columns("events") & NEW_COLUMNS
    make_event(batch, maker, "out", qty_out=1)  # the narrow rule is back
    run("SET CONSTRAINTS ALL IMMEDIATE")
    run("TRUNCATE events CASCADE")

    migrate("events", EVENTS_0003)
    assert columns("events") >= NEW_COLUMNS


@pytest.mark.usefixtures("forward_again")
def test_0003_undo_refuses_while_a_sale_exists() -> None:
    migration("events", EVENTS_0003)
    batch, maker = a_batch()
    for order in ("SO-1", "SO-2"):
        make_event(
            batch, maker, "sale", sale_channel="shopify", order_id=order, qty_out=1
        )

    with pytest.raises(RuntimeError) as caught:
        migrate("events", EVENTS_0002)

    assert says_count(caught.value, 2), caught.value
    assert is_applied("events", EVENTS_0003)
    assert columns("events") >= NEW_COLUMNS
    assert len(fetch_all("SELECT 1 FROM events WHERE action = 'sale'")) == 2


# ---------------------------------------------------- references 0010–0012
@pytest.mark.usefixtures("forward_again")
def test_0010_to_0012_undo_in_order_and_forward_again() -> None:
    migration("references", REFERENCES_0012)
    migrate("references", REFERENCES_0009)  # events 0003 goes back first
    assert not has_table("sale_channels")
    assert not is_applied("events", EVENTS_0003)
    assert not fetch_all(
        "SELECT 1 FROM reasons WHERE applies_to IN ('contamination', 'out')"
    )

    migrate("references", REFERENCES_0012)

    assert has_table("sale_channels")
    assert len(fetch_all("SELECT 1 FROM sale_channels")) == 4
    # The first undo ran on a flushed database; this one has the seeded rows.
    migrate("references", REFERENCES_0009)
    assert not has_table("sale_channels")
    assert not fetch_all(
        "SELECT 1 FROM reasons WHERE applies_to IN ('contamination', 'out')"
    )


@pytest.mark.usefixtures("forward_again")
def test_0012_undo_refuses_while_the_admin_added_a_channel() -> None:
    migration("references", REFERENCES_0012)
    with as_system():
        insert(
            "sale_channels",
            {"code": "tiktok", "label": "TikTok", "active": True},
            "code",
        )

    with pytest.raises(RuntimeError, match="tiktok"):
        migrate("references", REFERENCES_0011)

    assert is_applied("references", REFERENCES_0012)
    assert fetch_all("SELECT 1 FROM sale_channels WHERE code = 'tiktok'")


@pytest.mark.usefixtures("forward_again")
def test_0012_undo_refuses_while_a_seeded_reason_is_used() -> None:
    migration("references", REFERENCES_0012)
    batch, maker = a_batch()
    make_event(batch, maker, "out", reason_code="out_given_away", qty_out=1)

    with pytest.raises(RuntimeError, match="out_given_away"):
        migrate("references", REFERENCES_0011)

    assert is_applied("references", REFERENCES_0012)
    assert fetch_all("SELECT 1 FROM reasons WHERE code = 'out_given_away'")


@pytest.mark.django_db
@pytest.mark.parametrize("app", ["events", "references"])
def test_u14a_leaves_no_model_change_unmigrated(app: str) -> None:
    migration("events", EVENTS_0003)
    migration("references", REFERENCES_0012)

    call_command("makemigrations", app, "--check", "--dry-run", verbosity=0)


# --------------------------------------------------------------- the guards
@pytest.mark.django_db
def test_s3_2_sale_channels_guards_belong_to_0011() -> None:
    mine = [g for g in guards.GUARDS if g.name.startswith("sale_channels_")]

    assert {g.name for g in mine} >= set(GUARDED)
    assert {g.migration for g in mine} == {f"references.{REFERENCES_0011}"}


@pytest.mark.django_db
@pytest.mark.parametrize("trigger", GUARDED)
def test_s3_2_the_guard_reports_a_missing_trigger(trigger: str) -> None:
    run(f"DROP TRIGGER {trigger} ON sale_channels")

    with pytest.raises(CommandError, match=trigger):
        call_command("cucumber_check_guards")
