"""U1.5 design §4.1: a subculture session, a standalone Quarantine, a Release.

A session is up to three operations in one transaction under one resend
guard (F1): the subculture (units used out of the parent, an Intake on each
new child), a Contamination for the units thrown away, and a Quarantine for
the units kept. The two extra operation ids come from the form's one id.

G2 stubs: G3 builds them.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime

from django.contrib.auth.models import User
from django.db.models import QuerySet

from cucumber.batches.models import Batch
from cucumber.events.services import Saved
from cucumber.references.fixed import CountUnit

MOST_CHILDREN = 20  # spec Q4 (a); a typo guard
CHILD_UNITS = (CountUnit.PLANT, CountUnit.VESSEL)  # F4, Q2
NOT_BUILT = "U1.5 G3"


@dataclass(frozen=True)
class Session:
    """What the Subculture page collects."""

    taken: int  # T, in the parent's unit
    children: int  # n
    per_child: int  # c, in the children's unit
    count_unit: str  # the children's
    container_type_code: str
    media_code: str | None
    stage_code: str | None
    thrown: int = 0  # t, contaminated, thrown away
    thrown_reason: str | None = None
    kept: int = 0  # k, contaminated, kept
    note: str = ""
    occurred_at: datetime | None = None
    staff_id: int | None = None

    @property
    def used(self) -> int:
        """u = T − t − k (spec Q3a b)."""
        return self.taken - self.thrown - self.kept


def check_session(parent: Batch, session: Session) -> str:
    """Every rule of design §4.1 under the parent's lock; the tidied note."""
    raise NotImplementedError(NOT_BUILT)


def session_ids(operation_id: uuid.UUID) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    """The subculture's id, then the Contamination's and the Quarantine's (F1)."""
    raise NotImplementedError(NOT_BUILT)


def session_batches(operation_id: uuid.UUID) -> QuerySet[Batch]:
    """Every batch the session made, the same on a first save and a resend (F8)."""
    raise NotImplementedError(NOT_BUILT)


def subculture_session(
    operation_id: uuid.UUID, recorded_by: User, batch_id: int, session: Session
) -> Saved:
    """Save the session: all three operations, or none (AC10)."""
    raise NotImplementedError(NOT_BUILT)


def write_session(
    operation_id: uuid.UUID, recorded_by: User, batch_id: int, session: Session
) -> Saved:
    """The writes of `subculture_session`, inside its transaction."""
    raise NotImplementedError(NOT_BUILT)


def quarantine(
    operation_id: uuid.UUID,
    recorded_by: User,
    batch_id: int,
    qty: int,
    note: str = "",
    occurred_at: datetime | None = None,
    *,
    staff_id: int | None = None,
) -> Saved:
    """Move `qty` units of any open batch into a new quarantined child (Q6)."""
    raise NotImplementedError(NOT_BUILT)


def release(
    operation_id: uuid.UUID,
    recorded_by: User,
    batch_id: int,
    note: str = "",
    occurred_at: datetime | None = None,
    *,
    staff_id: int | None = None,
) -> Saved:
    """Clear a batch's quarantine; no count changes (AC18)."""
    raise NotImplementedError(NOT_BUILT)
