"""Rules for the batches app. Views call these; they never hold rules themselves.

U1.3 (design §4.1, §6): start a batch over the event core's `save_operation`,
and the batches that are empty but still open.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime

from django.contrib.auth.models import User

from cucumber.batches.models import Batch
from cucumber.events.services import Saved

START_QTY_MAX = 10_000_000  # 10 kg of seed in mg (design §4.1)


@dataclass(frozen=True)
class Start:
    """What the Start page asks for (design §4.1, §5.3)."""

    location_code: str
    stage_code: str | None
    count_unit: str
    container_type_code: str
    qty: int
    plants_per_vessel: int | None = None
    occurred_at: datetime | None = None


def start_batch(
    operation_id: uuid.UUID, by: User, plant_id: int, start: Start
) -> Saved:
    """A new `intake` batch for the plant, with its opening Intake (§4.1)."""
    raise NotImplementedError("U1.3 G3")


@dataclass(frozen=True)
class EmptyBatch:
    """A row of the empty-but-open list: the batch and when it reached 0."""

    batch: Batch
    reached_zero_at: datetime


def empty_but_open() -> list[EmptyBatch]:
    """Open batches at 0, oldest first by the date they reached 0 (§6)."""
    raise NotImplementedError("U1.3 G3")
