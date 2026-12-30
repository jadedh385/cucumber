"""What the U5.7 tests share (design §9, contracts in design §14).

A test that needs the pages or the subtraction asks for `reservations_on`: the
flag is made off by `reservations 0001`, and a committing test's flush removes
the row, so `switch` puts it back either way.
"""

import uuid
from typing import Any

from django.contrib.auth.models import User
from django.db import connection
from django.test import Client
from waffle.models import Flag

from cucumber.accounts.tests.helpers import Response
from cucumber.batches.tests.conftest import started
from cucumber.core.management.commands.cucumber_flag import ALWAYS_OFF
from cucumber.core.tests.rows import (
    as_int,
    as_system,
    fetch_one,
    insert,
    make_operation,
    run,
)
from cucumber.events.entries import LogEntry, log_entry
from cucumber.reservations.ledger import FLAG, OpenOrder, open_orders
from cucumber.reservations.services import release, reserve

SHOPIFY = "shopify"
LINE = "line"
RESERVATIONS = "/reservations/"
TABLES = ("reservations", "reservation_releases")


def switch(on: bool) -> None:
    """Set-up: the off switch (Q5), as the Owner's `cucumber_flag` sets it."""
    with as_system():
        Flag.objects.update_or_create(
            name=FLAG, defaults={**ALWAYS_OFF, "everyone": on}
        )


def reserved(
    by: User, plant: int, qty: int, order: str = "SO-1", channel: str = SHOPIFY
) -> int:
    """One saved reservation; its id."""
    operation = reserve(uuid.uuid4(), by, plant, qty, channel, order).operation_id
    return as_int(
        fetch_one("SELECT id FROM reservations WHERE operation_id = %s", [operation])[0]
    )


def released(by: User, reservation: int, qty: int, reason: str = "cancelled") -> None:
    release(uuid.uuid4(), by, reservation, qty, reason)


def sold(
    by: User,
    batch: int,
    qty: int,
    order: str = "SO-1",
    channel: str = SHOPIFY,
    **values: Any,
) -> int:
    """One saved sale; the event's id."""
    entry = LogEntry("sale", qty, sale_channel=channel, order_id=order, **values)
    [event] = log_entry(uuid.uuid4(), by, batch, entry).event_ids
    return event


def vessels_at_p4(by: User, plant: int, qty: int, per: int | None) -> int:
    """A batch of `qty` vessels at P4, `per` plants in each."""
    return started(
        by, plant, stage_code="P4", media_code=None, qty=qty, plants_per_vessel=per
    )


def orders_of(plant: int) -> tuple[OpenOrder, ...]:
    return open_orders([plant])[plant]


def open_of(plant: int) -> dict[tuple[str, str], int]:
    """(channel, order ID in lower case) → plants still reserved."""
    return {
        (order.channel, order.order_id.lower()): order.quantity
        for order in orders_of(plant)
    }


def rows_written() -> tuple[int, ...]:
    """Rows in both tables, the operations and the trail: unchanged means
    nothing was saved."""
    counted = (*TABLES, "operations", "audit_log")
    return tuple(
        as_int(fetch_one(f"SELECT count(*) FROM {table}")[0])  # noqa: S608
        for table in counted
    )


def has_table(table: str) -> bool:
    return fetch_one("SELECT to_regclass(%s)", [table])[0] is not None


# ------------------------------------------------------- rows by plain SQL (§3)
def insert_reservation(plant: int, by: int, **overrides: object) -> int:
    values = {
        "operation_id": make_operation(by),
        "plant_id": plant,
        "quantity": 5,
        "sale_channel": SHOPIFY,
        "order_id": "SO-1",
        "recorded_by": by,
        **overrides,
    }
    with as_system():
        return as_int(insert("reservations", values))


def insert_release(reservation: int, by: int, **overrides: object) -> int:
    values = {
        "operation_id": make_operation(by),
        "reservation_id": reservation,
        "quantity": 1,
        "reason": "reduced",
        "recorded_by": by,
        **overrides,
    }
    with as_system():
        return as_int(insert("reservation_releases", values))


def empty_the_ledger() -> None:
    """Clean-up for migration tests: the tables are append-only, so TRUNCATE."""
    if connection.in_atomic_block:
        run("SET CONSTRAINTS ALL IMMEDIATE")
    if has_table("reservations"):
        run("TRUNCATE reservations, reservation_releases")


# ----------------------------------------------------------------- the pages (§4)
def reserve_url(plant: int) -> str:
    return f"/plants/{plant}/reserve/"


def release_url(reservation: int) -> str:
    return f"/reservations/{reservation}/release/"


def reserve_form(qty: object = 5, /, **overrides: object) -> dict[str, object]:
    return {
        "operation_id": str(uuid.uuid4()),
        "step": "save",
        "qty": str(qty),
        "sale_channel": SHOPIFY,
        "order_id": "SO-1",
        **overrides,
    }


def release_form(qty: object, /, **overrides: object) -> dict[str, object]:
    return {
        "operation_id": str(uuid.uuid4()),
        "step": "save",
        "qty": str(qty),
        "reason": "cancelled",
        **overrides,
    }


def listed(client: Client, **query: str | int) -> Response:
    return client.get(RESERVATIONS, query)
