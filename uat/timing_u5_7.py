"""U5.7 G5 timing: the Reservations page, availability and saves at 10× (design §10).

`timing_u5_2.py`'s load, plus four orders on every plant (three released, one
still open), 200 more open orders on the busy plant, and 1,000 sales for open
orders. Same set-up: `DB_NAME=cucumber_timing`, freshly made and migrated, then

    PYTHONPATH=.:uat .venv/bin/python uat/timing_u5_7.py
"""

import sys
import uuid

import timing_u0_10a as t  # noqa: E402  (sets Django up)
import timing_u5_2 as u52  # noqa: E402
from django.contrib.auth.models import User  # noqa: E402
from django.db import connection  # noqa: E402
from django.urls import reverse  # noqa: E402

from cucumber.core.audit import SYSTEM, audited  # noqa: E402
from cucumber.events.services import NewEvent, save_operation  # noqa: E402
from cucumber.reservations.ledger import open_orders, reserved_plants  # noqa: E402
from cucumber.reservations.services import release, reserve  # noqa: E402
from scripts import timing_10x as base  # noqa: E402
from scripts import timing_login as login  # noqa: E402

ORDERS = 4  # per plant; all but the last are released in full
BUSY_ORDERS = 200
SALES = 1_000
TARGET = "< 2 s"

# One operation and one reservation for each (plant, order number).
RESERVE_SQL = """
WITH asked AS (
    SELECT p.id AS plant, k, md5('r' || p.id || '-' || k)::uuid AS op
    FROM plants p CROSS JOIN generate_series(%(first)s, %(last)s) AS k
    WHERE p.id = ANY(%(plants)s)
), ops AS (
    INSERT INTO operations (id, recorded_by) SELECT op, %(tech)s FROM asked
)
INSERT INTO reservations
    (operation_id, plant_id, quantity, sale_channel, order_id, recorded_by)
SELECT op, plant, 2, %(channel)s, 'T-' || plant || '-' || k, %(tech)s FROM asked
"""
RELEASE_SQL = """
WITH asked AS (
    SELECT id, quantity, md5('x' || id)::uuid AS op FROM reservations
    WHERE order_id = ANY(%(orders)s)
), ops AS (
    INSERT INTO operations (id, recorded_by) SELECT op, %(tech)s FROM asked
)
INSERT INTO reservation_releases
    (operation_id, reservation_id, quantity, reason, recorded_by)
SELECT op, id, quantity, 'cancelled', %(tech)s FROM asked
"""


def load_orders(tech_id: int, busy: int, channel: str) -> None:
    plants = base.column("SELECT id FROM plants ORDER BY id")
    params: base.SqlParams = {"tech": tech_id, "channel": channel}
    base.run_sql(RESERVE_SQL, {**params, "plants": plants, "first": 1, "last": ORDERS})
    base.run_sql(
        RESERVE_SQL,
        {**params, "plants": [busy], "first": ORDERS + 1, "last": ORDERS + BUSY_ORDERS},
    )
    gone = [f"T-{plant}-{k}" for plant in plants for k in range(1, ORDERS)]
    base.run_sql(RELEASE_SQL, {"tech": tech_id, "orders": gone})
    base.run_sql("UPDATE waffle_flag SET everyone = true WHERE name = 'reservations'")


def sell(tech: User, plant: int, batch: int, channel: str) -> None:
    save_operation(
        uuid.uuid4(),
        tech,
        [
            NewEvent(
                "sale",
                batch_id=batch,
                qty_out=1,
                sale_channel=channel,
                order_id=f"T-{plant}-{ORDERS}",
            )
        ],
    )


def batch_of(plant: int) -> int:
    return base.column(
        "SELECT id FROM batches WHERE plant_id = %s ORDER BY id LIMIT 1", [plant]
    )[0]


def main() -> None:
    base.check_database(connection.settings_dict["NAME"])
    with connection.cursor() as cursor:
        cursor.execute("SET statement_timeout = 0")
        busy = u52.load()
        staff = base.make_staff()
        admin = login.load(login.LoginScale())[0]
        with connection.cursor() as reader:
            reader.execute("SELECT code FROM sale_channels WHERE active ORDER BY code")
            channel = reader.fetchone()[0]
        with audited(SYSTEM, via=base.LOADED_BY):
            load_orders(staff.tech.pk, busy, channel)
        others = base.column(
            "SELECT id FROM plants WHERE id <> %s ORDER BY id LIMIT %s",
            [busy, SALES + base.RUNS * 2],
        )
        for plant in others[:SALES]:
            sell(staff.tech, plant, batch_of(plant), channel)
        base.run_sql("ANALYZE")
        cursor.execute(f"SET statement_timeout = '{t.STATEMENT_LIMIT_SECONDS}s'")

    held = reserved_plants()
    open_count = sum(len(orders) for orders in open_orders(held).values())
    # A load that reserves nothing would time empty pages and still pass.
    if open_count < len(held):
        raise SystemExit(f"the load holds too little: {open_count} open orders")

    listed = u52.listed_plants()
    typical = next(plant for plant in listed if plant != busy)
    pages = [
        ("Reservations page 1", reverse("reservations")),
        ("Reservations last page", reverse("reservations") + "?page=last"),
        ("Reservations, one plant", f"{reverse('reservations')}?plant={busy}"),
        ("Plants list", reverse("plants")),
        ("Plant page, typical", reverse("plant", args=[typical])),
        (f"Plant page, {BUSY_ORDERS}+ orders", reverse("plant", args=[busy])),
        ("Sale form, busy plant", reverse("batch_sale", args=[batch_of(busy)])),
    ]
    slowest = t.Slowest()
    rows = ["| Page or save | Queries | Median | p95 | Target (p95) |"]
    rows.append("|---|--:|--:|--:|--|")
    with connection.execute_wrapper(slowest):
        client = login.log_in(admin)
        for name, url in pages:
            rows.append(f"{t.page_row(slowest, client, name, url)} {TARGET} |")

        made: list[int] = []

        def make(number: int) -> None:
            done = reserve(uuid.uuid4(), staff.admin, busy, 1, channel, f"NEW-{number}")
            made.append(
                base.column(
                    "SELECT id FROM reservations WHERE operation_id = %s",
                    [done.operation_id],
                )[0]
            )

        fresh = others[SALES : SALES + base.RUNS]
        batches = [batch_of(plant) for plant in fresh]
        saves = [
            ("Reserve (busy plant)", make),
            (
                "Release (busy plant)",
                lambda n: release(uuid.uuid4(), staff.admin, made[n], 1, "cancelled"),
            ),
            (
                "Save a sale for an order",
                lambda n: sell(staff.tech, fresh[n], batches[n], channel),
            ),
        ]
        for name, action in saves:
            took = base.timed(action, base.RUNS)
            rows.append(
                f"| {name} | | {took.median:.1f} ms | {took.p95:.1f} ms | {TARGET} |"
            )
    sys.stdout.write(
        f"Loaded: {len(held):,} plants with reservations, {open_count:,} open orders, "
        f"{SALES:,} sales.\n\n"
        + "\n".join(rows)
        + f"\n\n## Slowest statements (the limit is {t.STATEMENT_LIMIT_SECONDS} s)\n\n"
        f"{slowest.table()}\n"
    )


if __name__ == "__main__":
    main()
