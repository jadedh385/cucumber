"""What a Void or Correction would change, shown before it is saved (U1.4b §4).

The check step runs the real `write_void` / `write_correction` inside a
transaction that is always rolled back, so it can't disagree with the save.
A refusal (`Refused`) passes through unchanged; nothing is ever written.

Red until G3: the two previews are stubs.
"""

import uuid
from dataclasses import dataclass

from django.contrib.auth.models import User

from cucumber.batches.models import Batch
from cucumber.events.models import Event
from cucumber.events.services import Restated


@dataclass(frozen=True)
class BatchChange:
    """One batch a fix touches."""

    batch: Batch
    before: int  # live count now
    after: int  # live count once the fix is saved
    becomes: str | None  # "voided", "open" (a Close voided), or None


@dataclass(frozen=True)
class FixPreview:
    """What the check step shows."""

    originals: tuple[
        Event, ...
    ]  # every event the Void takes back / the Correction restates
    changes: tuple[BatchChange, ...]


def preview_void(
    recorded_by: User,
    operation_id: uuid.UUID,
    event_id: int,
    reason_code: str | None,
    note: str = "",
) -> FixPreview:
    raise NotImplementedError("U1.4b G3")


def preview_correction(
    recorded_by: User,
    operation_id: uuid.UUID,
    event_id: int,
    reason_code: str,
    restated: Restated,
    note: str = "",
) -> FixPreview:
    raise NotImplementedError("U1.4b G3")
