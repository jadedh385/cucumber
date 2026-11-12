"""U1.4a design §4: one logged event on an open batch (Count, Contamination,
Out, Sale, Loss).

`check_log` holds every rule and writes nothing; `log_entry` saves one event
through `save_operation`, checking it again under the batch's lock.

G2: the names and shapes the tests use. G3 builds them.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime

from django.contrib.auth.models import User

from cucumber.batches.models import Batch
from cucumber.events.services import Saved
from cucumber.references.fixed import Action

# G3: "sale" becomes `Action.SALE` with `events 0003_sale`.
LOGGED = (Action.COUNT, Action.CONTAMINATION, Action.OUT, "sale", Action.LOSS)


@dataclass(frozen=True)
class LogEntry:
    """What one log page collects."""

    action: str
    qty: int  # a count's number, or the units taken out
    reason_code: str | None = None  # contamination, out, loss
    sale_channel: str | None = None  # sale
    order_id: str | None = None  # sale
    note: str = ""
    occurred_at: datetime | None = None


@dataclass(frozen=True)
class Outcome:
    """What the entry does at its own date (design §4, review 6)."""

    before: int  # the total just before it, in dated order
    after: int  # the total just after it
    live_after: int  # the batch's live count once it is saved


def check_log(batch: Batch, entry: LogEntry) -> Outcome:
    """Every rule of design §6 for `entry` on `batch`; writes nothing."""
    raise NotImplementedError("U1.4a G3")


def log_entry(
    operation_id: uuid.UUID, recorded_by: User, batch_id: int, entry: LogEntry
) -> Saved:
    """Save `entry` as one operation of one event (design §4)."""
    raise NotImplementedError("U1.4a G3")
