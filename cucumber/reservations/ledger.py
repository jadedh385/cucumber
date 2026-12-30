"""What is still reserved, worked out from the rows (U5.7 design F1, F5).

Reads only, and always the truth: the off switch is asked by the callers
(design §14). Only `batches/availability.py` takes these numbers from stock.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

FLAG = "reservations"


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


def is_on() -> bool:
    """The off switch (Q5), read from the database each time."""
    raise NotImplementedError("U5.7 G3")


def open_orders(plant_ids: Iterable[int]) -> dict[int, tuple[OpenOrder, ...]]:
    """Each plant asked for, with its open orders, oldest first. One query."""
    raise NotImplementedError("U5.7 G3")
