"""U1.11: correct a batch's container type (design §4).

One row update; the `batches` audit trigger records old, new, person, time
and reason. No event, no new table.
"""

from dataclasses import dataclass
from datetime import datetime

from django.contrib.auth.models import User
from django.db.models import OuterRef, Subquery
from django.db.models.fields.json import KT

from cucumber.accounts.permissions import (
    NotAllowed,
    Permission,
    Standing,
    may,
    require,
    standing,
)
from cucumber.batches.models import Batch, BatchStatus
from cucumber.batches.services import check_estimate
from cucumber.core.audit import Reason, audited
from cucumber.core.expressions import TransactionNow
from cucumber.core.models import AuditLog
from cucumber.core.refusals import Refused, database_refusals, refuse, said
from cucumber.events.permissions import UNDO_WINDOW
from cucumber.events.writing import lock_batches
from cucumber.plants.lifecycle import checked_required_note
from cucumber.references.fixed import CountUnit
from cucumber.references.lists import ListName
from cucumber.references.models import ContainerType
from cucumber.references.reading import check_active

CONTAINER_KEY = "container_type_code"
ESTIMATE_KEY = "plants_per_vessel"


@dataclass(frozen=True)
class ContainerChange:
    """What the form posted (design §4)."""

    container_type_code: str
    plants_per_vessel: int | None  # None = leave as it is, column omitted (F6)
    reason: str
    seen_container_code: str  # what the form was rendered against (F9)


@dataclass(frozen=True)
class ContainerChanged:
    """One past change. The person and the labels come in the one read, so the
    batch page costs a single query; the words are built in container_pages.py."""

    at: datetime
    actor_id: int | None
    old_code: str
    new_code: str
    old_estimate: int | None
    new_estimate: int | None
    note: str
    actor: User | None = None
    old_label: str = ""  # "" when the container is gone from the list
    new_label: str = ""


def check_may_change(by: User, batch: Batch, current: Standing | None = None) -> None:
    """Permission first, then voided: role_not_allowed / batch_container_too_late /
    batch_container_voided (design §4). A page that read `standing` passes it."""
    current = current or standing(by)
    if not current.is_active:
        raise NotAllowed("account_not_active")
    if not may(current.role, Permission.CORRECT_BATCH_CONTAINER):
        mine = may(current.role, Permission.FIX_OWN_BATCH_CONTAINER)
        if not mine or batch.created_by_id != by.pk:
            raise NotAllowed("role_not_allowed")
        in_window = Batch.objects.filter(
            pk=batch.pk, created_at__gt=TransactionNow() - UNDO_WINDOW
        ).exists()  # the database's clock, not Python's
        if not in_window:
            raise refuse("batch_container_too_late")
    if batch.status == BatchStatus.VOIDED:
        raise refuse("batch_container_voided")


def container_open_to(
    user: User, batch: Batch, current: Standing | None = None
) -> bool:
    """The batch page's button: `check_may_change` passes."""
    try:
        check_may_change(user, batch, current)
    except (NotAllowed, Refused):
        return False
    return True


def _plain_rules(by: User, change: ContainerChange) -> str:
    """Before any lock: who, the reason, the estimate's range, the list."""
    require(by, Permission.FIX_OWN_BATCH_CONTAINER)
    note = checked_required_note(change.reason)
    check_estimate(CountUnit.VESSEL, change.plants_per_vessel)
    check_active(ListName.CONTAINER_TYPES, change.container_type_code)
    return note


def _judge(by: User, batch: Batch, change: ContainerChange) -> dict[str, object]:
    """The rules that need the batch; returns the columns to update (§3, §15.2)."""
    check_may_change(by, batch)
    if change.container_type_code == batch.container_type_id:
        label = ContainerType.objects.get(pk=batch.container_type_id).label
        raise said("batch_container_unchanged", container=label)
    if change.seen_container_code != batch.container_type_id:
        raise refuse("batch_container_changed")
    check_estimate(batch.count_unit, change.plants_per_vessel)
    changes: dict[str, object] = {"container_type_id": change.container_type_code}
    estimate = change.plants_per_vessel
    if estimate is not None and estimate != batch.plants_per_vessel:
        changes[ESTIMATE_KEY] = estimate  # blank leaves the column alone (F6)
    return changes


def check_change(by: User, batch_id: int, change: ContainerChange) -> Batch:
    """Every rule of `change_container`, read only: the check step."""
    _plain_rules(by, change)
    batch = Batch.objects.filter(pk=batch_id).first()
    if batch is None:
        raise refuse("batch_not_found")
    _judge(by, batch, change)
    return batch


def change_container(by: User, batch_id: int, change: ContainerChange) -> Batch:
    """Change the batch's container (and estimate), under its lock."""
    note = _plain_rules(by, change)
    with database_refusals(), audited(by, reason=Reason("", note)):
        batch = lock_batches({batch_id})[batch_id]
        changes = _judge(by, batch, change)
        Batch.objects.filter(pk=batch_id).update(**changes)
    return Batch.objects.get(pk=batch_id)


def _label_of(key: str) -> Subquery:
    """The label of the container whose code the annotation `key` holds."""
    code = ContainerType.objects.filter(pk=OuterRef(key)).values("label")[:1]
    return Subquery(code)


def container_changes(batch_id: int) -> list[ContainerChanged]:
    """The batch's container changes from the audit trail, newest first (one query)."""
    rows = (
        AuditLog.objects.filter(
            table_name="batches",
            row_pk=str(batch_id),
            action="update",
            before__has_key=CONTAINER_KEY,
        )
        .select_related("actor")
        .annotate(was=KT(f"before__{CONTAINER_KEY}"), now=KT(f"after__{CONTAINER_KEY}"))
        .exclude(was__isnull=True)  # U1.3's fill gave the first container: not a change
        .annotate(old_label=_label_of("was"), new_label=_label_of("now"))
        .order_by("-at", "-id")
    )
    return [
        ContainerChanged(
            at=row.at,
            actor_id=row.actor_id,
            old_code=(row.before or {})[CONTAINER_KEY],
            new_code=(row.after or {})[CONTAINER_KEY],
            old_estimate=(row.before or {}).get(ESTIMATE_KEY),
            new_estimate=(row.after or {}).get(ESTIMATE_KEY),
            note=row.note or "",
            actor=row.actor,
            old_label=row.old_label or "",
            new_label=row.new_label or "",
        )
        for row in rows
    ]
