"""U5.7 design §3: `reservations 0001` and `events 0005`, forward and back.

- `reservations 0001` makes both tables and the flag, off. Its undo refuses
  while a row exists or the flag is on.
- `events 0005` adds the duplicate-sale guard. Past duplicates don't stop it,
  and its undo loses nothing.

These tests migrate the test database itself, so they commit; everything is
migrated forward again afterwards. Each looks its migration up by name first,
so before G3 it stops on "Cannot find".
"""

import importlib
from collections.abc import Iterator

import pytest
from django.core.management import call_command
from waffle.models import Flag

from cucumber.core.tests.rows import (
    fetch_all,
    fetch_one,
    make_batch,
    make_event,
    make_plant,
    refused_by,
    run,
)
from cucumber.core.tests.stock import make_staff, restore_reference_rows
from cucumber.core.tests.trail import accept_noticed_truncates
from cucumber.reservations.ledger import FLAG
from cucumber.reservations.tests.support import (
    TABLES,
    empty_the_ledger,
    has_table,
    insert_release,
    insert_reservation,
    switch,
)

FIRST = ("reservations", "0001_initial")
SALE_ONCE = ("events", "0005_sale_once")
BEFORE_SALE_ONCE = "0004_subculture_no_units"


def found(app: str, name: str) -> None:
    try:
        importlib.import_module(f"cucumber.{app}.migrations.{name}")
    except ModuleNotFoundError:
        pytest.fail(f"Cannot find a migration {app}.{name} (U5.7 G3)")


def migrate(app: str, name: str) -> None:
    call_command("migrate", app, name, verbosity=0)


@pytest.fixture
def forward_again(transactional_db: None) -> Iterator[None]:
    try:
        yield
    finally:
        empty_the_ledger()
        run("TRUNCATE events CASCADE")
        call_command("migrate", verbosity=0)


def a_plant() -> tuple[int, int]:
    """(plant, maker), after the flush's set-up."""
    restore_reference_rows()
    maker = make_staff("maker", "supervisor").pk
    return make_plant(maker), maker


def a_sale(batch: int, maker: int, order: str = "SO-1") -> int:
    return make_event(
        batch, maker, "sale", sale_channel="shopify", order_id=order, qty_out=1
    )


# --------------------------------------------------------- reservations 0001
@pytest.mark.usefixtures("forward_again")
def test_0001_undo_and_redo_on_an_empty_ledger() -> None:
    found(*FIRST)

    migrate(FIRST[0], "zero")
    assert not any(has_table(table) for table in TABLES)
    assert not Flag.objects.filter(name=FLAG).exists()

    migrate(*FIRST)
    assert all(has_table(table) for table in TABLES)
    assert Flag.objects.get(name=FLAG).everyone is False


@pytest.mark.usefixtures("forward_again")
def test_0001_undo_refuses_while_a_reservation_exists() -> None:
    found(*FIRST)
    plant, maker = a_plant()
    insert_release(insert_reservation(plant, maker), maker)

    with pytest.raises(RuntimeError, match="reservations"):
        migrate(FIRST[0], "zero")

    assert fetch_one("SELECT count(*) FROM reservations") == (1,)
    assert fetch_one("SELECT count(*) FROM reservation_releases") == (1,)


@pytest.mark.usefixtures("forward_again")
def test_0001_undo_refuses_while_the_flag_is_on() -> None:
    found(*FIRST)
    restore_reference_rows()
    switch(on=True)

    with pytest.raises(RuntimeError, match=FLAG):
        migrate(FIRST[0], "zero")

    assert has_table("reservations")


@pytest.mark.django_db
def test_0001_makes_the_flag_off() -> None:
    """Q5: the Owner turns it on at release."""
    found(*FIRST)

    flag = Flag.objects.get(name=FLAG)

    assert (flag.everyone, flag.superusers, flag.staff) == (False, False, False)


# --------------------------------------------------------------- events 0005
@pytest.mark.usefixtures("forward_again")
def test_0005_past_duplicates_do_not_stop_it_and_new_ones_are_refused() -> None:
    found(*SALE_ONCE)
    migrate("events", BEFORE_SALE_ONCE)
    plant, maker = a_plant()
    batch = make_batch(plant, maker)
    kept = [a_sale(batch, maker), a_sale(batch, maker)]

    migrate(*SALE_ONCE)

    rows = fetch_all("SELECT id FROM events WHERE action = 'sale' ORDER BY id")
    assert [row[0] for row in rows] == kept
    with refused_by("sale_already_recorded"):
        a_sale(batch, maker)


@pytest.mark.usefixtures("forward_again")
def test_0005_undo_drops_the_guard_and_keeps_every_sale() -> None:
    found(*SALE_ONCE)
    plant, maker = a_plant()
    batch = make_batch(plant, maker)
    a_sale(batch, maker)

    migrate("events", BEFORE_SALE_ONCE)

    a_sale(batch, maker)  # allowed again
    assert fetch_one("SELECT count(*) FROM events") == (2,)
    assert not fetch_all("SELECT 1 FROM pg_proc WHERE proname = 'cucumber_sale_once'")
    migrate(*SALE_ONCE)
    with refused_by("sale_already_recorded"):
        a_sale(batch, maker)


# -------------------------------------------------------------------- both
@pytest.mark.django_db
def test_u5_7_leaves_no_model_change_unmigrated() -> None:
    found(*FIRST)
    found(*SALE_ONCE)

    call_command("makemigrations", "--check", "--dry-run", verbosity=0)


@pytest.mark.django_db
def test_s3_the_guard_check_passes_with_both_migrations() -> None:
    """Deploy step 3b: an unknown table or trigger would stop the release."""
    found(*FIRST)
    found(*SALE_ONCE)
    accept_noticed_truncates()

    call_command("cucumber_check_guards")
