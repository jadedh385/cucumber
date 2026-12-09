"""U1.1 design §7, §8: `plants 0004` (pg_trgm), `0005` (the flag), the guard,
and the `name_key_of` refactor. U1.2 design §7: `0006` lets a Retired or
Voided plant have no source; its undo refuses while one has none.

`0004` creates the extension as the database owner and its undo drops it
only if `0004` made it (review F9). `0005` adds `plants_add`, off for
everyone with every waffle switch set, as System; its undo removes the
flag's group rows, then the flag. The guard reports a missing `pg_trgm`.

The forward and undo tests migrate the test database itself, so they
commit, and every app is migrated forward again afterwards. Each first
looks the migration up by name, so before G3 it stops on "Cannot find".

U1.12 design §3: `0007` drops `plant_portfolio_needs_zoho_link`; its undo
refuses while an unlinked bought plant is in the Portfolio.

Contracts G2 fixed: `0005`'s step is `add_flag(apps, schema_editor)` and
its undo `remove_flag(apps, schema_editor)`, refusing with `RuntimeError`
as references `0008` does.
"""

import importlib
from collections.abc import Iterator
from types import ModuleType

import pytest
from django.apps import apps
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db.models import F, Value
from waffle.models import Flag

from cucumber.core import guards
from cucumber.core.audit import SYSTEM_USERNAME
from cucumber.core.management.commands.cucumber_flag import ALWAYS_OFF
from cucumber.core.refusals import MESSAGES
from cucumber.core.tests.rows import (
    AppConnection,
    fetch_all,
    fetch_one,
    give_sku,
    make_plant,
    make_vendor,
    refused_by,
    run,
    update,
)
from cucumber.core.tests.stock import make_staff, restore_reference_rows
from cucumber.core.tests.trail import (
    as_system,
    audit_mark,
    audit_rows_since,
    system_id,
)
from cucumber.plants.models import Plant, name_key_of

BEFORE_U11 = "0003_sku_grows"
PLANTS_0004 = "0004_trigram"
PLANTS_0005 = "0005_plants_add_flag"
PLANTS_0006 = "0006_source_rule"
PLANTS_0008 = "0008_remove_plants_add_flag"


def migration(name: str) -> ModuleType:
    try:
        return importlib.import_module(f"cucumber.plants.migrations.{name}")
    except ModuleNotFoundError:
        pytest.fail(f"Cannot find a migration plants.{name} (not built yet)")


def migrate(name: str) -> None:
    call_command("migrate", "plants", name, verbosity=0)


@pytest.fixture
def forward_again(transactional_db: None) -> Iterator[None]:
    try:
        yield
    finally:
        call_command("migrate", verbosity=0)


def has_trgm() -> bool:
    return bool(fetch_all("SELECT 1 FROM pg_extension WHERE extname = 'pg_trgm'"))


# ------------------------------------------------------------ 0004 (pg_trgm)
@pytest.mark.usefixtures("forward_again")
def test_0004_creates_pg_trgm_as_the_owner_and_its_undo_drops_it() -> None:
    migration(PLANTS_0004)
    migrate(BEFORE_U11)
    run("DROP EXTENSION IF EXISTS pg_trgm")

    migrate(PLANTS_0004)
    owner = fetch_one(
        "SELECT extowner::regrole::text = current_user FROM pg_extension"
        " WHERE extname = 'pg_trgm'"
    )[0]
    migrate(BEFORE_U11)

    assert owner is True
    assert not has_trgm()


@pytest.mark.usefixtures("forward_again")
def test_f9_0004_undo_keeps_a_pg_trgm_that_was_there_before() -> None:
    migration(PLANTS_0004)
    migrate(BEFORE_U11)
    run("CREATE EXTENSION IF NOT EXISTS pg_trgm")

    migrate(PLANTS_0004)
    migrate(BEFORE_U11)

    assert has_trgm()


@pytest.mark.django_db
def test_the_app_role_may_use_the_trigram_functions(app_db: AppConnection) -> None:
    """The functions are PUBLIC: `cucumber_app` needs no new grant (§8)."""
    row = app_db.execute(
        "SELECT word_similarity('pink princes', 'pink princess')"
    ).fetchone()

    assert row is not None and float(str(row[0])) >= 0.6


@pytest.mark.django_db
def test_the_guard_list_has_pg_trgm() -> None:
    guard = guards.Guard(guards.Kind.EXTENSION, "pg_trgm", f"plants.{PLANTS_0004}")

    assert guard in guards.GUARDS


@pytest.mark.django_db
def test_the_guard_reports_a_missing_pg_trgm() -> None:
    run("DROP EXTENSION IF EXISTS pg_trgm")

    with pytest.raises(CommandError, match="pg_trgm"):
        call_command("cucumber_check_guards")


# -------------------------------------------------------- 0005 (plants_add)
@pytest.mark.usefixtures("forward_again")
def test_0005_the_flag_is_there_and_off_for_everyone() -> None:
    migration(PLANTS_0005)
    migrate(PLANTS_0004)  # a flushed database has no flag: 0005 adds it again
    migrate(PLANTS_0005)
    flag = Flag.objects.get(name="plants_add")

    assert flag.everyone is False
    assert {field: getattr(flag, field) for field in ALWAYS_OFF} == ALWAYS_OFF
    assert list(flag.groups.all()) == []


@pytest.mark.usefixtures("forward_again")
def test_0005_is_audited_as_system_and_its_undo_removes_the_flag() -> None:
    migration(PLANTS_0005)
    migrate(PLANTS_0004)
    mark = audit_mark()

    migrate(PLANTS_0005)
    added = audit_rows_since(mark, "waffle_flag")
    mark = audit_mark()
    migrate(PLANTS_0004)
    removed = audit_rows_since(mark, "waffle_flag")

    assert [(row.action, row.actor_id, row.via) for row in added] == [
        ("insert", system_id(), "migration")
    ]
    assert [row.action for row in removed] == ["delete"]
    assert not Flag.objects.filter(name="plants_add").exists()


@pytest.mark.usefixtures("forward_again")
def test_0005_keeps_a_flag_someone_made_before_it_ran() -> None:
    migration(PLANTS_0005)
    migrate(PLANTS_0004)
    with as_system():
        Flag.objects.create(name="plants_add", everyone=True, **ALWAYS_OFF)

    migrate(PLANTS_0005)

    assert Flag.objects.get(name="plants_add").everyone is True


@pytest.mark.usefixtures("forward_again")
def test_0005_undo_removes_the_flags_group_rows_first() -> None:
    """Off for everyone, the flag goes; its group rows are gone before it."""
    migration(PLANTS_0005)
    migrate(PLANTS_0004)  # a flushed database has no flag: put it back
    migrate(PLANTS_0005)
    with as_system():
        group, _ = Group.objects.get_or_create(name="owner")
        flag = Flag.objects.get(name="plants_add")
        flag.groups.add(group)
        flag.groups.clear()  # the Owner switched it off again

    migrate(PLANTS_0004)

    assert not Flag.objects.filter(name="plants_add").exists()


@pytest.mark.usefixtures("forward_again")
@pytest.mark.parametrize("how", ["everyone", "a group"])
def test_0005_undo_refuses_while_the_flag_is_on(how: str) -> None:
    migration(PLANTS_0005)
    migrate(PLANTS_0004)
    migrate(PLANTS_0005)
    with as_system():
        flag = Flag.objects.get(name="plants_add")
        if how == "everyone":
            Flag.objects.filter(pk=flag.pk).update(everyone=True)
        else:
            flag.groups.add(Group.objects.get_or_create(name="owner")[0])

    with pytest.raises(RuntimeError, match="plants_add"):
        migrate(PLANTS_0004)

    assert Flag.objects.filter(name="plants_add").exists()


@pytest.mark.django_db
def test_0005_without_the_system_account_stops_naming_it() -> None:
    step = migration(PLANTS_0005)
    run("ALTER TABLE auth_user DISABLE TRIGGER USER")
    try:
        run(
            "UPDATE auth_user SET username = 'gone@example.com',"
            " email = 'gone@example.com' WHERE username = %s",
            [SYSTEM_USERNAME],
        )
    finally:
        run("ALTER TABLE auth_user ENABLE TRIGGER USER")
    mark = audit_mark()

    with pytest.raises(RuntimeError, match=SYSTEM_USERNAME):
        step.add_flag(apps, None)

    assert audit_rows_since(mark) == []


# --------------------------------------------- 0008 (the flag is removed)
def switch_on_plants_add() -> None:
    with as_system():
        flag = Flag.objects.get(name="plants_add")
        Flag.objects.filter(pk=flag.pk).update(everyone=True)
        flag.groups.add(Group.objects.get_or_create(name="owner")[0])


@pytest.mark.usefixtures("forward_again")
def test_0008_removes_the_flag_even_when_it_is_on_and_audits_it_as_system() -> None:
    migration(PLANTS_0008)
    migrate(PLANTS_0004)
    migrate(PLANTS_0006)  # 0005 adds the flag on the way
    switch_on_plants_add()
    mark = audit_mark()

    migrate(PLANTS_0008)

    removed = audit_rows_since(mark, "waffle_flag")
    assert not Flag.objects.filter(name="plants_add").exists()
    assert [(row.action, row.actor_id, row.via) for row in removed] == [
        ("delete", system_id(), "migration")
    ]


@pytest.mark.usefixtures("forward_again")
def test_0008_with_no_flag_there_changes_nothing() -> None:
    migration(PLANTS_0008)
    migrate(PLANTS_0006)
    with as_system():
        Flag.objects.filter(name="plants_add").delete()
    mark = audit_mark()

    migrate(PLANTS_0008)

    assert audit_rows_since(mark, "waffle_flag") == []


@pytest.mark.usefixtures("forward_again")
def test_0008_undo_writes_nothing_and_0005_undo_still_runs() -> None:
    migration(PLANTS_0008)
    migrate(PLANTS_0008)
    mark = audit_mark()

    migrate(PLANTS_0004)

    assert audit_rows_since(mark, "waffle_flag") == []
    assert not Flag.objects.filter(name="plants_add").exists()


# ------------------------------------------------ the name_key_of refactor (§7)
@pytest.mark.django_db
def test_the_column_is_name_key_of_full_name() -> None:
    field = Plant._meta.get_field("name_key")

    assert field.expression == name_key_of(F("full_name"))  # type: ignore[attr-defined]


@pytest.mark.django_db
@pytest.mark.parametrize(
    "typed", ["PINK “princess”", "  'Pink'   Princess ", '"pink" ‘princess’']
)
def test_name_key_of_folds_typed_text_as_the_column_does(user: int, typed: str) -> None:
    plant = make_plant(user, full_name="Pink Princess")

    stored, folded = (
        Plant.objects.filter(pk=plant)
        .annotate(folded=name_key_of(Value(typed)))
        .values_list("name_key", "folded")
        .get()
    )

    assert stored == folded == "pink princess"


@pytest.mark.django_db
def test_the_refactor_needs_no_migration() -> None:
    """`makemigrations --check` stays clean after `NAME_KEY` → `name_key_of`."""
    call_command("makemigrations", "plants", "--check", "--dry-run", verbosity=0)


# ----------------------------------------- U1.2 0006 (the source rule, Q3)
PLANTS_0006 = "0006_source_rule"


def source_less(status: str, name: str = "No source") -> int:
    """A plant with no source, written straight into the table."""
    restore_reference_rows()  # the earlier tests' flush emptied the reasons
    maker = make_staff(f"maker_{name.replace(' ', '_').lower()}", None)
    return make_plant(maker.pk, full_name=name, status=status, source=None)


@pytest.mark.usefixtures("forward_again")
def test_0006_undo_and_redo_on_clean_data() -> None:
    migration(PLANTS_0006)
    migrate(PLANTS_0005)

    with refused_by("plant_source_required"):
        source_less("retired")

    migrate(PLANTS_0006)
    assert source_less("retired", "Allowed again")


@pytest.mark.usefixtures("forward_again")
def test_0006_undo_refuses_while_a_retired_or_voided_plant_has_no_source() -> None:
    migration(PLANTS_0006)
    plant = source_less("voided")

    with pytest.raises(RuntimeError, match="source") as caught:
        migrate(PLANTS_0005)

    assert "1" in str(caught.value)
    assert Plant.objects.get(pk=plant).source is None
    assert fetch_all(
        "SELECT 1 FROM django_migrations WHERE app = 'plants' AND name = %s",
        [PLANTS_0006],
    )


# ------------------------------- U1.12 0007 (bought plants need no Zoho link)
PLANTS_0007 = "0007_purchase_link_rule"
LINK_RULE = "plant_portfolio_needs_zoho_link"


def unlinked_in_portfolio(name: str = "Unlinked") -> int:
    """A bought Portfolio plant with no vendor or reference, written straight in."""
    restore_reference_rows()
    maker = make_staff(f"maker_{name.lower()}", None)
    plant = make_plant(maker.pk, full_name=name, source="purchase")
    give_sku(plant, "PHL001", maker.pk)
    with as_system():
        update("plants", plant, {"status": "portfolio"})
    return plant


def rule_in_catalogue() -> bool:
    return bool(
        fetch_all(
            "SELECT 1 FROM pg_constraint WHERE conname = %s"
            " AND connamespace = 'public'::regnamespace",
            [LINK_RULE],
        )
    )


@pytest.mark.usefixtures("forward_again")
def test_0007_the_database_no_longer_has_the_link_rule() -> None:
    migration(PLANTS_0007)

    assert not rule_in_catalogue()
    assert unlinked_in_portfolio()


@pytest.mark.usefixtures("forward_again")
def test_0007_changes_no_row() -> None:
    migration(PLANTS_0007)
    migrate(PLANTS_0006)
    restore_reference_rows()
    maker = make_staff("maker_kept", None)
    make_plant(maker.pk, full_name="Kept", source="purchase")  # in Collection
    # At 0006 a Portfolio plant can only be linked (bought) or not bought at all.
    linked = make_plant(maker.pk, full_name="Linked", source="purchase")
    gift = make_plant(maker.pk, full_name="Gift", source="gift")
    for sku, plant, extra in (
        ("PHL001", linked, {"vendor_id": make_vendor(), "zoho_ref": "EXP-0001"}),
        ("PHL002", gift, {}),
    ):
        give_sku(plant, sku, maker.pk)
        with as_system():
            update("plants", plant, {"status": "portfolio", **extra})
    rows = "SELECT * FROM plants ORDER BY id"
    before = fetch_all(rows)

    migrate(PLANTS_0007)

    assert fetch_all(rows) == before


@pytest.mark.usefixtures("forward_again")
def test_0007_undo_puts_the_check_back_on_clean_data() -> None:
    migration(PLANTS_0007)
    migrate(PLANTS_0006)

    assert rule_in_catalogue()
    with refused_by(LINK_RULE):
        unlinked_in_portfolio()


@pytest.mark.usefixtures("forward_again")
def test_0007_undo_refuses_naming_the_count_and_changes_nothing() -> None:
    migration(PLANTS_0007)
    plant = unlinked_in_portfolio()

    with pytest.raises(RuntimeError, match="previous release") as caught:
        migrate(PLANTS_0006)

    assert "1 bought Portfolio plant" in str(caught.value)
    assert not rule_in_catalogue()
    assert Plant.objects.get(pk=plant).status == "portfolio"
    assert fetch_all(
        "SELECT 1 FROM django_migrations WHERE app = 'plants' AND name = %s",
        [PLANTS_0007],
    )


def test_0007_both_link_refusals_are_gone() -> None:
    assert {"plant_needs_zoho_link", LINK_RULE}.isdisjoint(MESSAGES)
