"""Reserve plants for an order, and release them (U5.7 design §4, §6).

Every rule is here, under the plant's lock; the `check_*` functions run the
same rules for a form's check step and write nothing.
"""

import uuid
from dataclasses import dataclass
from enum import StrEnum

from django.contrib.auth.models import User

from cucumber.events.services import Saved


class ReleaseReason(StrEnum):
    CANCELLED = "cancelled"
    REDUCED = "reduced"


@dataclass(frozen=True)
class ReserveCheck:
    """What the check step says (F8): over-reserving is allowed, and said."""

    order_id: str  # tidied
    free: int  # plants not promised to another order
    short: int  # how many of the plants asked for are not there yet


@dataclass(frozen=True)
class ReleaseCheck:
    open: int  # reserved now, for the whole order (F5a)
    left: int  # still reserved after the release


def check_reserve(
    plant_id: int, qty: int, channel: str | None, order_id: str | None
) -> ReserveCheck:
    raise NotImplementedError("U5.7 G3")


def reserve(
    operation_id: uuid.UUID,
    by: User,
    plant_id: int,
    qty: int,
    channel: str | None,
    order_id: str | None,
) -> Saved:
    """One reservation, one operation. A resend gets the first result."""
    raise NotImplementedError("U5.7 G3")


def check_release(reservation_id: int, qty: int, reason: str | None) -> ReleaseCheck:
    raise NotImplementedError("U5.7 G3")


def release(
    operation_id: uuid.UUID,
    by: User,
    reservation_id: int,
    qty: int,
    reason: str | None,
) -> Saved:
    """Give back up to the order's open quantity (F5a)."""
    raise NotImplementedError("U5.7 G3")
