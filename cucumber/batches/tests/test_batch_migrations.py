"""U1.3 design §7: `batches 0003_count_unit`, forward and back, and its guards.

Forward adds `count_unit`, `container_type_code` and `plants_per_vessel`,
fills the rows that exist (`plant`, or `mg` at `S0`; `jar`; no estimate) as
System, then makes the first two NOT NULL and adds three checks and two
triggers. The undo refuses, naming the count, while any batch holds what the
fill wouldn't give back; it never changes data.

These tests migrate the test database itself, so they commit, and every app
is migrated forward again afterwards. Each first looks the migration up by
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
from cucumber.core.tests.rows import fetch_all, fetch_one, make_batch, make_plant, run
from cucumber.core.tests.stock import make_staff, restore_reference_rows
from cucumber.core.tests.trail import audit_mark, audit_rows_since, system_id

BATCHES_0002 = "0002_rules"
BATCHES_0003 = "0003_count_unit"
NEW_COLUMNS = {"count_unit", "container_type_code", "plants_per_vessel"}
TRIGGERS = ["batch_count_unit_fixed", "batch_seed_stage_fixed"]


def migration(name: str) -> ModuleType:
    try:
        return importlib.import_module(f"cucumber.batches.migrations.{name}")
    except ModuleNotFoundError:
        pytest.fail(f"Cannot find a migration batches.{name} (not built yet)")


def migrate(name: str) -> None:
    call_command("migrate", "batches", name, verbosity=0)


@pytest.fixture
def forward_again(transactional_db: None) -> Iterator[None]:
    try:
        yield
    finally:
        call_command("migrate", verbosity=0)


def columns() -> set[str]:
    rows = fetch_all(
        "SELECT column_name FROM information_schema.columns"
        " WHERE table_name = 'batches'"
    )
    return {str(row[0]) for row in rows}


def is_applied() -> bool:
    return bool(
        fetch_all(
            "SELECT 1 FROM django_migrations WHERE app = 'batches' AND name = %s",
            [BATCHES_0003],
        )
    )


def a_maker() -> int:
    restore_reference_rows()  # an earlier test's flush emptied the lists
    return make_staff("maker", "tech").pk


# --------------------------------------------------------------- forward
@pytest.mark.usefixtures("forward_again")
def test_0003_forward_on_an_empty_table_adds_the_columns() -> None:
    migration(BATCHES_0003)
    migrate(BATCHES_0002)
    assert not columns() & NEW_COLUMNS

    migrate(BATCHES_0003)

    assert columns() >= NEW_COLUMNS
    nullable = fetch_all(
        "SELECT column_name FROM information_schema.columns"
        " WHERE table_name = 'batches' AND is_nullable = 'YES'"
        " AND column_name = ANY(%s)",
        [sorted(NEW_COLUMNS)],
    )
    assert [str(row[0]) for row in nullable] == ["plants_per_vessel"]


@pytest.mark.usefixtures("forward_again")
def test_0003_forward_fills_the_rows_that_exist_as_system() -> None:
    migration(BATCHES_0003)
    migrate(BATCHES_0002)
    maker = a_maker()
    plant = make_plant(maker)
    grown = make_batch(plant, maker, location_code="lab", stage_code="P2")
    seeds = make_batch(plant, maker, stage_code="S0")
    mark = audit_mark()

    migrate(BATCHES_0003)

    query = (
        "SELECT count_unit, container_type_code, plants_per_vessel"
        " FROM batches WHERE id = %s"
    )
    assert fetch_one(query, [grown]) == ("plant", "jar", None)
    assert fetch_one(query, [seeds]) == ("mg", "jar", None)
    filled = audit_rows_since(mark, "batches")
    assert len(filled) == 2
    assert {row.actor_id for row in filled} == {system_id()}


# ------------------------------------------------------------------ undo
@pytest.mark.usefixtures("forward_again")
def test_0003_undo_and_redo_on_clean_data() -> None:
    migration(BATCHES_0003)
    maker = a_maker()
    make_batch(make_plant(maker), maker, stage_code="S0")  # the fill's own values

    migrate(BATCHES_0002)
    assert not columns() & NEW_COLUMNS
    assert not fetch_all("SELECT 1 FROM pg_trigger WHERE tgname = ANY(%s)", [TRIGGERS])

    migrate(BATCHES_0003)
    assert columns() >= NEW_COLUMNS


@pytest.mark.usefixtures("forward_again")
@pytest.mark.parametrize(
    "held",
    [
        {"count_unit": "vessel"},
        {"count_unit": "seed", "stage_code": "S0"},
        {"container_type_code": "magenta_box"},
        {"count_unit": "vessel", "plants_per_vessel": 5},
    ],
    ids=["a-vessel-batch", "a-seed-lot", "not-a-jar", "an-estimate"],
)
def test_0003_undo_refuses_while_a_batch_holds_what_the_fill_wouldnt_give(
    held: dict[str, object],
) -> None:
    migration(BATCHES_0003)
    maker = a_maker()
    plant = make_plant(maker)
    make_batch(plant, maker)  # one the fill would give back
    batch = make_batch(plant, maker, **held)
    other = make_batch(plant, maker, **held)  # two the fill wouldn't: say "2"

    with pytest.raises(RuntimeError) as caught:
        migrate(BATCHES_0002)

    assert re.search(r"(?<![\w.])2(?![\w.])", str(caught.value)), caught.value
    assert is_applied()
    assert columns() >= NEW_COLUMNS
    for column, value in held.items():
        query = f"SELECT {column} FROM batches WHERE id = %s"  # noqa: S608 (ours)
        assert fetch_one(query, [batch]) == (value,)
        assert fetch_one(query, [other]) == (value,)


# ---------------------------------------------------------------- the model
@pytest.mark.django_db
def test_0003_leaves_no_model_change_unmigrated() -> None:
    migration(BATCHES_0003)

    call_command("makemigrations", "batches", "--check", "--dry-run", verbosity=0)


# --------------------------------------------------------------- the guards
@pytest.mark.django_db
@pytest.mark.parametrize("trigger", TRIGGERS)
def test_f3_the_guard_list_has_each_trigger(trigger: str) -> None:
    names = {guard.name for guard in guards.GUARDS}

    assert trigger in names
    assert any(
        guard.name == trigger and guard.migration == f"batches.{BATCHES_0003}"
        for guard in guards.GUARDS
    )


@pytest.mark.django_db
@pytest.mark.parametrize("trigger", TRIGGERS)
def test_f3_the_guard_reports_a_missing_trigger(trigger: str) -> None:
    run(f"DROP TRIGGER {trigger} ON batches")

    with pytest.raises(CommandError, match=trigger):
        call_command("cucumber_check_guards")
