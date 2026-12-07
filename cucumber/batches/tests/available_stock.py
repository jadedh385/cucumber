"""What the U5.2 tests share (design §10, contracts in design §15).

Plant batches are taken in through U0.2b's `intake_into_new_batch`, so a test
is red only at the availability stub, not at a set-up.
"""

import uuid

from django.contrib.auth.models import User

from cucumber.batches.availability import SINGLE, SellingUnit, sellable
from cucumber.core.audit import Reason
from cucumber.core.tests.rows import update
from cucumber.core.tests.stock import intake_into_new_batch
from cucumber.core.tests.trail import as_system
from cucumber.events.subculture import quarantine
from cucumber.plants.tests.conftest import plant_in

# A plant that is switched off needs the reason its switch would (U0.7 AC11).
OFF_REASONS = {
    "retired": Reason("retire_no_longer_grown"),
    "voided": Reason("void_duplicate_entry"),
}


def portfolio(
    by: int, sku: str = "PHL004", minimum: int | None = None, **overrides: object
) -> int:
    """A Portfolio plant with its own minimum, or none (the default applies)."""
    return plant_in("portfolio", by, sku=sku, min_saleable_qty=minimum, **overrides)


def now_status(plant: int, status: str) -> None:
    """Set-up: the plant's status written straight in, batches or not."""
    with as_system(OFF_REASONS.get(status)):
        update("plants", plant, {"status": status})


def plants_at(
    by: User, plant: int, qty: int, stage: str | None = "P4", location: str = "nursery"
) -> int:
    """A batch of `qty` plants; the Nursery at P4 unless asked otherwise."""
    return intake_into_new_batch(by, plant, qty, location=location, stage=stage)


def quarantined(by: User, batch: int, qty: int) -> int:
    """`qty` of `batch` moved into a new quarantined child; the child's id."""
    return quarantine(uuid.uuid4(), by, batch, qty).batch_ids[0]


def units_of(plant: int, unit: SellingUnit = SINGLE) -> int:
    return sellable([plant], unit)[plant].units_available


def spec_fixture(by: User, plant: int) -> tuple[int, int, int]:
    """Spec §Size and gates: 12 open at P4, 8 quarantined, 5 at P2.

    The 8 are quarantined out of a batch of 20, which keeps 12. Returns
    (the 12, the 8, the 5).
    """
    twelve = plants_at(by, plant, 20)
    eight = quarantined(by, twelve, 8)
    five = plants_at(by, plant, 5, stage="P2")
    return twelve, eight, five
