"""The Change stage and Transfer pages (U1.6 design §5). Thin: read the form,
call the preview for the check step and the service for the save, shape the
answer. The rules are in `events/moves.py`; the flow is U1.5's `work_page`.
"""

from functools import partial

from django.contrib import messages
from django.http import HttpRequest, HttpResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from cucumber.accounts.permissions import Permission, allowed_for
from cucumber.accounts.views import signed_in_user
from cucumber.batches import move_pages, pages
from cucumber.batches.forms import StageChangeForm, TransferForm
from cucumber.batches.models import Batch
from cucumber.batches.subculture_views import WorkPage, work_page
from cucumber.batches.views import after_work, batch_or_404, done_by
from cucumber.core.requests import redirect_to
from cucumber.events.moves import (
    Move,
    destinations,
    may_change_unit,
    moved_batches,
    other_location,
    per_vessel,
    stage_change,
    transfer,
    write_stage_change,
    write_transfer,
)
from cucumber.events.previews import preview_move
from cucumber.references.fixed import SEED_STAGE, CountUnit
from cucumber.references.models import Location

# ------------------------------------------------------------- Change stage


def stage_form(request: HttpRequest, batch: Batch) -> StageChangeForm:
    others = done_by(request)["can_enter_for_others"]
    if request.method == "POST":
        return StageChangeForm(
            request.POST, current=batch.stage_id, can_enter_for_others=others
        )
    return StageChangeForm(
        initial=StageChangeForm.fresh(step="check"),
        current=batch.stage_id,
        can_enter_for_others=others,
    )


def stage_summary(request: HttpRequest, batch: Batch, form: StageChangeForm) -> str:
    data = form.cleaned_data
    preview = preview_move(
        signed_in_user(request),
        {batch.pk},
        lambda: write_stage_change(
            data["operation_id"],
            signed_in_user(request),
            batch.pk,
            data["stage"],
            data["note"],
            pages.occurred_at(data["date"]),
            staff_id=form.done_by,
        ),
    )
    return move_pages.stage_summary(batch, data["stage"], preview)


def stage_save(
    request: HttpRequest, batch: Batch, form: StageChangeForm
) -> HttpResponse:
    data = form.cleaned_data
    stage_change(
        data["operation_id"],
        signed_in_user(request),
        batch.pk,
        data["stage"],
        data["note"],
        pages.occurred_at(data["date"]),
        staff_id=form.done_by,
    )
    messages.success(request, move_pages.stage_done(batch_or_404(batch.pk)))
    return redirect_to(request, pages.batch_url(batch.pk))


STAGE_CHANGE = WorkPage("Change stage", stage_form, stage_summary, stage_save)


@allowed_for(Permission.LOG_WORK)
@never_cache
@require_http_methods(["GET", "POST"])
def batch_stage_change(request: HttpRequest, batch_id: int) -> HttpResponse:
    """`/batches/<id>/stage/`: the whole batch to another stage (§5.1)."""
    return work_page(request, batch_id, STAGE_CHANGE)


# ----------------------------------------------------------------- Transfer


def transfer_form(request: HttpRequest, batch: Batch) -> TransferForm:
    listed = destinations(batch)
    crosses = may_change_unit(batch)
    make = partial(
        TransferForm,
        unit=batch.count_unit,
        place=Location.objects.get(pk=other_location(batch)).label,
        destinations=move_pages.destination_choices(listed),
        destination_units={b.pk: b.count_unit for b in listed},
        may_change_unit=crosses,
        # Prefill factor for plants in; only a vessel batch has one (F2).
        per_vessel=per_vessel(batch)
        if crosses and batch.count_unit == CountUnit.VESSEL
        else None,
        can_enter_for_others=done_by(request)["can_enter_for_others"],
    )
    if request.method == "POST":
        return make(request.POST)
    # A new batch starts on the source's stage; a seed lot has none to pick.
    stage = None if batch.stage_id == SEED_STAGE else batch.stage_id
    return make(initial=TransferForm.fresh(step="check", into="new", stage=stage))


def move_from(form: TransferForm) -> Move:
    data = form.cleaned_data
    return Move(
        qty=data["qty"],
        destination_id=form.destination_id,
        stage_code=data["stage"] or None,
        media_code=data["media_code"] or None,
        qty_in=data.get("qty_in"),
        count_unit=data.get("count_unit") or None,
        container_type_code=data.get("container_type") or None,
        plants_per_vessel=data.get("plants_per_vessel"),
        note=data["note"],
        occurred_at=pages.occurred_at(data["date"]),
        staff_id=form.done_by,
    )


def transfer_summary(request: HttpRequest, batch: Batch, form: TransferForm) -> str:
    move = move_from(form)
    preview = preview_move(
        signed_in_user(request),
        moved_batches(batch.pk, move),
        lambda: write_transfer(
            form.cleaned_data["operation_id"], signed_in_user(request), batch.pk, move
        ),
    )
    return move_pages.transfer_summary(batch, move, preview)


def transfer_save(
    request: HttpRequest, batch: Batch, form: TransferForm
) -> HttpResponse:
    move = move_from(form)
    saved = transfer(
        form.cleaned_data["operation_id"], signed_in_user(request), batch.pk, move
    )
    made = [batch_or_404(pk) for pk in saved.batch_ids]
    into = batch_or_404(move.destination_id) if move.destination_id else None
    done = move_pages.transfer_done(batch_or_404(batch.pk), made, into)
    # Offers the Close when the source is at 0 (F9).
    return after_work(request, batch, done)


TRANSFER = WorkPage("Transfer", transfer_form, transfer_summary, transfer_save)


@allowed_for(Permission.LOG_WORK)
@never_cache
@require_http_methods(["GET", "POST"])
def batch_transfer(request: HttpRequest, batch_id: int) -> HttpResponse:
    """`/batches/<id>/transfer/`: units to the other place (§5.1)."""
    return work_page(request, batch_id, TRANSFER)
