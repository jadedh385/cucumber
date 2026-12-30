"""What is still reserved, worked out from the rows (U5.7 design F1, F5).

Reads only, and always the truth: the off switch is asked by the callers
(design §14). Only `batches/availability.py` takes these numbers from stock.
"""

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime

from django.db import connection
from waffle.models import Flag

from cucumber.batches.in_plants import basis
from cucumber.references.fixed import CountUnit

FLAG = "reservations"

# Every row that can change an open quantity, in the order it was saved. A sale
# counts at its own id, with its newest correction's quantity (F1).
ROWS_SQL = """
SELECT r.plant_id, r.sale_channel, lower(r.order_id), r.order_id, r.recorded_at,
    r.id, 'reserve' AS kind, r.quantity, NULL::text, NULL::text, NULL::int
FROM reservations r
WHERE r.plant_id = ANY(%(plants)s)
UNION ALL
SELECT r.plant_id, r.sale_channel, lower(r.order_id), r.order_id, x.recorded_at,
    x.id, 'release', x.quantity, NULL::text, NULL::text, NULL::int
FROM reservation_releases x
JOIN reservations r ON r.id = x.reservation_id
WHERE r.plant_id = ANY(%(plants)s)
UNION ALL
SELECT b.plant_id, e.sale_channel, lower(e.order_id), e.order_id, e.recorded_at,
    e.id, 'sold', coalesce(fix.qty_out, e.qty_out),
    b.count_unit, b.stage_code, b.plants_per_vessel
FROM events e
JOIN batches b ON b.id = e.batch_id
LEFT JOIN LATERAL (
    SELECT c.qty_out FROM events c
    WHERE c.corrects_event_id = e.id
        AND NOT EXISTS (SELECT 1 FROM events v WHERE v.voids_event_id = c.id)
    ORDER BY c.id DESC LIMIT 1
) fix ON true
WHERE b.plant_id = ANY(%(plants)s) AND e.action = 'sale'
    AND EXISTS (SELECT 1 FROM reservations r WHERE r.plant_id = b.plant_id)
    AND NOT EXISTS (SELECT 1 FROM events v WHERE v.voids_event_id = e.id)
ORDER BY 6
"""


@dataclass(frozen=True)
class OpenOrder:
    """One key (plant, channel, order ID ignoring case) with plants still reserved."""

    plant_id: int
    channel: str
    order_id: str  # as typed on the newest reservation
    quantity: int  # still open, in plants; never 0
    since_id: int  # the reservation that last raised the open quantity from 0
    since: datetime  # when that one was saved
    reservation_id: int  # the newest one, which a release records (F5a)
    is_estimate: bool = False  # a counted sale used a plants-per-vessel number
    key: str = ""  # the order ID as SQL lower() matches it (F9)


def is_on() -> bool:
    """The off switch (Q5), read from the database each time."""
    return bool(Flag.objects.filter(name=FLAG, everyone=True).exists())


def order_key(order_id: str) -> str:
    """SQL `lower()`, never Python's: the ledger and the trigger use it (F9)."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT lower(%s)", [order_id])
        return str(cursor.fetchone()[0])


def reserved_plants() -> list[int]:
    """Every plant that ever had a reservation."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT DISTINCT plant_id FROM reservations")
        return [row[0] for row in cursor.fetchall()]


def open_orders(plant_ids: Iterable[int]) -> dict[int, tuple[OpenOrder, ...]]:
    """Each plant asked for, with its open orders, oldest first. One query."""
    asked = list(set(plant_ids))
    if not asked:
        return {}
    with connection.cursor() as cursor:
        cursor.execute(ROWS_SQL, {"plants": asked})
        rows = cursor.fetchall()
    found: dict[tuple[int, str, str], OpenOrder] = {}
    for plant, channel, key, typed, at, row_id, kind, qty, unit, stage, per in rows:
        now = found.get((plant, channel, key))
        if kind == "reserve":
            new = OpenOrder(plant, channel, typed, qty, row_id, at, row_id, key=key)
            if now is not None and now.quantity:
                new = replace(
                    now,
                    order_id=typed,
                    quantity=now.quantity + qty,
                    reservation_id=row_id,
                )
            found[(plant, channel, key)] = new
        elif now is not None:
            is_estimate = now.is_estimate
            if kind == "sold":
                figure = basis(unit, stage, per)
                if figure.unit != CountUnit.PLANT:
                    continue
                qty, is_estimate = figure.of(qty), is_estimate or figure.is_estimate
            left = max(0, now.quantity - qty)
            found[(plant, channel, key)] = replace(
                now, quantity=left, is_estimate=is_estimate
            )
    still = sorted((o for o in found.values() if o.quantity), key=lambda o: o.since_id)
    return {pk: tuple(o for o in still if o.plant_id == pk) for pk in asked}
