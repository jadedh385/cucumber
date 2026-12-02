"""U1.11: correct a batch's container type (design §4).

One row update; the `batches` audit trigger records old, new, person, time
and reason. No event, no new table. The bodies come with G3 (G2 stubs).
"""

from dataclasses import dataclass
from datetime import datetime

from django.contrib.auth.models import User

from cucumber.batches.models import Batch

NOT_BUILT = "U1.11 G3"


@dataclass(frozen=True)
class ContainerChange:
    """What the form posted (design §4)."""

    container_type_code: str
    plants_per_vessel: int | None  # None = leave as it is, column omitted (F6)
    reason: str
    seen_container_code: str  # what the form was rendered against (F9)


@dataclass(frozen=True)
class ContainerChanged:
    """One past change, raw; labels and text are built in container_pages.py."""

    at: datetime
    actor_id: int | None
    old_code: str
    new_code: str
    old_estimate: int | None
    new_estimate: int | None
    note: str


def check_may_change(by: User, batch: Batch) -> None:
    """Permission first, then voided: role_not_allowed / batch_container_too_late /
    batch_container_voided (design §4)."""
    raise NotImplementedError(NOT_BUILT)


def container_open_to(user: User, batch: Batch) -> bool:
    """The batch page's button: `check_may_change` passes."""
    raise NotImplementedError(NOT_BUILT)


def check_change(by: User, batch_id: int, change: ContainerChange) -> Batch:
    """Every rule of `change_container`, read only: the check step."""
    raise NotImplementedError(NOT_BUILT)


def change_container(by: User, batch_id: int, change: ContainerChange) -> Batch:
    """Change the batch's container (and estimate), under its lock."""
    raise NotImplementedError(NOT_BUILT)


def container_changes(batch_id: int) -> list[ContainerChanged]:
    """The batch's container changes from the audit trail, newest first."""
    raise NotImplementedError(NOT_BUILT)
