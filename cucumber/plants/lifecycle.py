"""Moving a plant between statuses (U1.2 design §3, §4).

One service, `change_status`, holds the AC9 table and every rule; the pages
ask `moves_for` which buttons to show.
"""

import re
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from django.contrib.auth.models import User
from django.utils.translation import gettext as _

from cucumber.accounts.permissions import Permission, may, require, standing
from cucumber.batches.models import Batch, BatchStatus
from cucumber.core.audit import Reason, audited, checked_note, require_reason
from cucumber.core.expressions import TransactionNow
from cucumber.core.refusals import database_refusals, refuse, said
from cucumber.ids.formats import batch_id
from cucumber.ids.formats import plant_id as plant_label
from cucumber.ids.issuing import issue_next_sku, issue_sku, next_sku
from cucumber.plants.models import Plant, PlantSource, PlantStatus, PlantStatusChange
from cucumber.plants.services import tidy_text
from cucumber.references.labels import has_hidden_character
from cucumber.references.models import Reason as ListedReason
from cucumber.references.models import ReasonList


class Move(StrEnum):
    PROMOTE = "promote"
    DEMOTE = "demote"
    RETIRE = "retire"
    BRING_BACK = "bring-back"
    VOID = "void"


# AC9, with Void from every status but Voided (Q2 at G1).
MOVES: dict[PlantStatus, frozenset[Move]] = {
    PlantStatus.CANDIDATE: frozenset({Move.RETIRE, Move.VOID}),
    PlantStatus.COLLECTION: frozenset({Move.PROMOTE, Move.RETIRE, Move.VOID}),
    PlantStatus.PORTFOLIO: frozenset({Move.DEMOTE, Move.RETIRE, Move.VOID}),
    PlantStatus.RETIRED: frozenset({Move.BRING_BACK, Move.VOID}),
    PlantStatus.VOIDED: frozenset(),
}


@dataclass(frozen=True)
class StatusChange:
    move: Move
    from_status: PlantStatus  # what the page showed (AC12)
    note: str = ""
    reason_code: str = ""  # retire and void only
    previewed_sku: str = ""  # promote only: what the page showed (AC2)
    sku: str = ""  # promote only: a V.2 SKU to keep, import only (U1.10a)


@dataclass(frozen=True)
class Outcome:
    plant: Plant
    sku_issued: str | None  # a new SKU, else None (AC3)
    already_done: bool  # the double tap (§4.5)


# Button order on the plant page (§5.1).
BUTTON_ORDER = (Move.PROMOTE, Move.DEMOTE, Move.BRING_BACK, Move.RETIRE, Move.VOID)
TARGETS = {
    Move.PROMOTE: PlantStatus.PORTFOLIO,
    Move.DEMOTE: PlantStatus.COLLECTION,
    Move.RETIRE: PlantStatus.RETIRED,
    Move.VOID: PlantStatus.VOIDED,
}
REASON_LISTS = {Move.RETIRE: ReasonList.RETIRE, Move.VOID: ReasonList.VOID}
NOTE_MOVES = frozenset({Move.DEMOTE, Move.RETIRE, Move.BRING_BACK, Move.VOID})


def permission_for(move: Move) -> Permission:
    """The matrix row a move needs: Promote has its own (D-42)."""
    if move is Move.PROMOTE:
        return Permission.PROMOTE_PLANT
    return Permission.PLANT_LIFECYCLE


def moves_for(user: User, plant: Plant) -> tuple[Move, ...]:
    """The moves open on the plant now that the person's role allows."""
    current = standing(user)
    if not current.is_active:
        return ()
    open_now = MOVES[PlantStatus(plant.status)]
    return tuple(
        move
        for move in BUTTON_ORDER
        if move in open_now and may(current.role, permission_for(move))
    )


def preview_sku(plant: Plant) -> str:
    """What the confirm page shows: its own SKU, else the genus's next (§4.3)."""
    return plant.sku_id or next_sku(plant.genus_id)


def status_text(status: str) -> str:
    return str(PlantStatus(status).label)


def move_done(move: Move) -> str:
    """The move as a past participle, for "A Collection plant can't be demoted"."""
    return {
        Move.PROMOTE: _("promoted"),
        Move.DEMOTE: _("demoted"),
        Move.RETIRE: _("retired"),
        Move.BRING_BACK: _("brought back"),
        Move.VOID: _("voided"),
    }[move]


DOUBLE_TAP_WINDOW = timedelta(seconds=10)  # a second tap, not a stale tab (G4)
FIRST_BATCH_REASON = (
    "first batch"  # the history row of a Candidate's first batch (§4.2)
)
LINE_BREAKS = re.compile(r"[\r\n]+")  # a pasted note is one line, not a refusal


def checked_required_note(text: str) -> str:
    """A reason typed on a page: one line, no hidden characters, 1-500 characters."""
    note = tidy_text(LINE_BREAKS.sub(" ", text))
    if has_hidden_character(note):
        raise refuse("status_note_chars")
    checked_note(Reason("", note))
    if not note:
        raise refuse("status_note_required")
    return note


def checked_reason(change: StatusChange) -> tuple[Reason | None, str]:
    """The note and, for Retire and Void, the listed reason; before any write."""
    if change.move not in NOTE_MOVES:  # a Promote's note is dropped (Q at G2)
        return None, ""
    note = checked_required_note(change.note)
    if change.move in REASON_LISTS:
        return require_reason(
            Reason(change.reason_code, note), REASON_LISTS[change.move]
        ), note
    return None, note


def latest_change(plant_pk: int, **where: object) -> PlantStatusChange | None:
    """The newest history row; a transaction's rows share `changed_at` (§17)."""
    rows = PlantStatusChange.objects.filter(plant_id=plant_pk, **where)
    return rows.order_by("-changed_at", "-id").first()


def status_before_retiring(plant: Plant) -> PlantStatus:
    """Bring back lands here (§4.4): the history, else Collection or Candidate."""
    kept = PlantStatusChange.objects.filter(
        plant_id=plant.pk, to_status=PlantStatus.RETIRED
    ).exclude(from_status=PlantStatus.RETIRED)
    row = kept.order_by("-changed_at", "-id").first()
    if row is not None:
        return PlantStatus(row.from_status)
    return PlantStatus.COLLECTION if plant.source else PlantStatus.CANDIDATE


def target_of(plant: Plant, move: Move) -> PlantStatus:
    return status_before_retiring(plant) if move is Move.BRING_BACK else TARGETS[move]


def same_move_again(by: User, plant: Plant, change: StatusChange) -> Outcome | None:
    """A double tap (§4.5): the move just made, by this person, in the window."""
    if change.move not in MOVES[change.from_status]:
        return None
    target = target_of(plant, change.move)
    row = latest_change(plant.pk)
    if row is None or plant.status != target:
        return None
    same = (row.changed_by_id, row.from_status, row.to_status) == (
        by.pk,
        change.from_status,
        target,
    )
    recent = PlantStatusChange.objects.filter(
        pk=row.pk, changed_at__gt=TransactionNow() - DOUBLE_TAP_WINDOW
    )
    if not (same and recent.exists()):
        return None
    return Outcome(plant, row.sku_assigned or plant.sku_id, already_done=True)


def check_open(plant: Plant, move: Move) -> None:
    """AC9: the table says whether the move is open from here."""
    status = PlantStatus(plant.status)
    if move in MOVES[status]:
        return
    if status is PlantStatus.CANDIDATE and move is Move.PROMOTE:
        raise refuse("plant_needs_intake")
    raise said("plant_move_not_open", status=status_text(status), move=move_done(move))


def check_source(plant: Plant, target: PlantStatus) -> None:
    """A Collection or Portfolio plant has a source; Retire and Void may clear it."""
    if target in (PlantStatus.COLLECTION, PlantStatus.PORTFOLIO) and not plant.source:
        raise refuse("plant_needs_source")


def check_link(plant: Plant) -> None:
    """AC4: a purchase joins the Portfolio only with its vendor and Zoho reference."""
    if plant.source != PlantSource.PURCHASE:
        return
    missing = [
        label
        for label, value in (
            (_("vendor"), plant.vendor_id),
            (_("Zoho reference"), plant.zoho_ref),
        )
        if value is None
    ]
    if missing:
        raise said("plant_needs_zoho_link", missing=_(" and ").join(missing))


def check_batches(plant: Plant, move: Move) -> None:
    """AC7, AC10: Retire waits for open batches, Void for any batch."""
    batches = Batch.objects.filter(plant_id=plant.pk).order_by("id")
    if move is Move.RETIRE:
        if (open_one := batches.filter(status=BatchStatus.OPEN).first()) is not None:
            raise said("plant_has_open_batch", batch=batch_id(open_one.pk))
    elif move is Move.VOID and batches.exists():
        raise refuse("plant_has_batches")


def history_reason(change: StatusChange, note: str) -> str | None:
    """Retire and Void freeze the reason's label with the note (§6.1)."""
    if change.move is Move.PROMOTE:
        return None
    if change.move not in REASON_LISTS:
        return note
    label = ListedReason.objects.get(pk=change.reason_code).label
    return f"{label}: {note}"


def change_status(by: User, plant_id: int, change: StatusChange) -> Outcome:
    """Make one move on a plant, or refuse with nothing written (§4.2)."""
    require(by, permission_for(change.move))
    reason, note = checked_reason(change)
    with database_refusals(), audited(by, reason=reason):
        # Retire and Void take a full FOR UPDATE, which waits for a batch insert that
        # has committed. A batch still uncommitted is not seen: U1.3's batch service
        # must lock the plant and check its status itself (carry-forward).
        is_closing = change.move in (Move.RETIRE, Move.VOID)
        plant = (
            Plant.objects.select_for_update(no_key=not is_closing)
            .filter(pk=plant_id)
            .first()
        )
        if plant is None:
            raise refuse("plant_not_found")
        if plant.status != change.from_status:
            if (again := same_move_again(by, plant, change)) is not None:
                return again
            raise said("plant_changed_meanwhile", status=status_text(plant.status))
        check_open(plant, change.move)
        target = target_of(plant, change.move)
        check_source(plant, target)
        if target is PlantStatus.PORTFOLIO:
            check_link(plant)
        check_batches(plant, change.move)
        issued = None
        if change.move is Move.PROMOTE and plant.sku_id is None:
            issued = (
                issue_sku(plant.pk, plant.genus_id, change.sku, by)
                if change.sku
                else issue_next_sku(plant.pk, plant.genus_id, by)
            )
        Plant.objects.filter(pk=plant.pk).update(
            status=target, **({"sku_id": issued} if issued else {})
        )
        PlantStatusChange.objects.create(
            plant_id=plant.pk,
            from_status=plant.status,
            to_status=target,
            sku_assigned=issued,
            changed_by=by,
            reason=history_reason(change, note),
        )
        return Outcome(Plant.objects.get(pk=plant.pk), issued, already_done=False)


def check_takes_batch(plant: Plant) -> None:
    """A Retired or Voided plant has no open batch, new or reopened (§4.2, §4.5)."""
    if plant.status in (PlantStatus.RETIRED, PlantStatus.VOIDED):
        raise said(
            "plant_takes_no_batch",
            plant=plant_label(plant.pk),
            status=status_text(plant.status),
        )


def check_reopen(plant_ids: Collection[int]) -> None:
    """Under the plant locks: a Close may be voided only on a plant that is held."""
    for plant in Plant.objects.filter(pk__in=plant_ids).order_by("id"):
        check_takes_batch(plant)


def check_can_start(plant: Plant) -> None:
    """May this plant take a new batch? A Candidate needs a source first."""
    check_takes_batch(plant)
    if plant.status == PlantStatus.CANDIDATE and plant.source is None:
        raise said("batch_plant_needs_source", plant=plant_label(plant.pk))


def first_batch_promoted(plant_id: int, saved_at: datetime) -> bool:
    """Did the save at `saved_at` (the batch's `created_at`) make it Collection?"""
    return PlantStatusChange.objects.filter(
        plant_id=plant_id, reason=FIRST_BATCH_REASON, changed_at=saved_at
    ).exists()


def take_new_batches(by: User, plant_ids: Collection[int]) -> None:
    """Under the plant locks: may these plants take a new batch? (U1.3 §4.2).

    The status is read now, with the lock held, so a Retire that committed
    while this save waited is seen. Retired or Voided: refused. A Candidate
    with a source becomes Collection, with a history row.
    """
    plants = list(Plant.objects.filter(pk__in=plant_ids).order_by("id"))
    if len(plants) != len(set(plant_ids)):
        raise refuse("plant_not_found")  # lock_plants locks nothing for a missing id
    for plant in plants:
        check_can_start(plant)
        if plant.status != PlantStatus.CANDIDATE:
            continue
        Plant.objects.filter(pk=plant.pk).update(status=PlantStatus.COLLECTION)
        PlantStatusChange.objects.create(
            plant_id=plant.pk,
            from_status=PlantStatus.CANDIDATE,
            to_status=PlantStatus.COLLECTION,
            changed_by=by,
            reason=FIRST_BATCH_REASON,
        )
