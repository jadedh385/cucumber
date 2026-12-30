"""The batch pages (U1.3 design §5, §10). Thin: read the form, call a service,
shape the answer.

A save says what happened and goes on: a 302, or to htmx a 204 with
`HX-Redirect`. A refusal shows by its field: htmx gets the form alone (422), a
plain POST the whole page (200). Role refusals are `NotAllowed`, a 403 that no
view catches.
"""

from typing import Any

from django.contrib import messages
from django.contrib.auth.models import User
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_safe

from cucumber.accounts.permissions import (
    Permission,
    Standing,
    allowed_for,
    may,
    standing,
)
from cucumber.accounts.views import signed_in_user
from cucumber.batches import container_pages, pages
from cucumber.batches.answers import refused_on
from cucumber.batches.availability import short_after_sale
from cucumber.batches.container import container_changes, container_open_to
from cucumber.batches.forms import (
    LOG_FORMS,
    CloseForm,
    LogForm,
    ReopenForm,
    SplitForm,
    StartForm,
)
from cucumber.batches.line import top_id
from cucumber.batches.line_pages import line_url
from cucumber.batches.models import Batch, BatchStatus
from cucumber.batches.services import (
    Start,
    check_start,
    check_start_reads,
    empty_but_open,
    start_batch,
)
from cucumber.core.answers import answer_refused
from cucumber.core.kit import Table
from cucumber.core.refusals import Refused, refuse, said
from cucumber.core.requests import is_htmx, redirect_to
from cucumber.events.entries import REASONED, LogEntry, check_log, log_entry
from cucumber.events.models import Action, Event
from cucumber.events.permissions import can_void
from cucumber.events.reviews import QueueFilter, reviewer_from, waiting_operations
from cucumber.events.services import close, split, void
from cucumber.plants.lifecycle import check_can_start, first_batch_promoted
from cucumber.plants.models import Plant
from cucumber.plants.pages import label_of
from cucumber.plants.services import tidy_text
from cucumber.references.fixed import SEED_STAGE, count_words
from cucumber.references.models import ContainerType, Location, Reason, SaleChannel
from cucumber.reservations.pages import sale_section

START_PAGE = "batches/start.html"
START_FORM = "batches/_start_form.html"
SPLIT_PAGE = "batches/split.html"
SPLIT_FORM = "batches/_split_form.html"
CLOSE_PAGE = "batches/close.html"
CLOSE_FORM = "batches/_close_form.html"
REOPEN_PAGE = "batches/reopen.html"
REOPEN_FORM = "batches/_reopen_form.html"
LOG_PAGE = "batches/log.html"
LOG_FORM = START_FORM  # the same check, Save and Change form
# Loss has its own row (`SPLIT_CLOSE_LOSS`), so its own view (U1.4a §5.1).
WORK_ACTIONS = (Action.COUNT, Action.CONTAMINATION, Action.OUT, Action.SALE)
TAKES_RESERVED = gettext_lazy(
    "This takes plants reserved for another order, which will be short."
)


def done_by(request: HttpRequest) -> dict[str, bool]:
    """Forms for a reviewer get "Done by"; a Tech's has no such field (AC16)."""
    who = standing(signed_in_user(request))
    return {"can_enter_for_others": may(who.role, Permission.ENTER_FOR_OTHERS)}


def with_done_by(request: HttpRequest, form: Any, summary: str) -> str:
    """The check step adds "Done by Mali." when the work isn't the saver's."""
    if form.done_by in (None, signed_in_user(request).pk):
        return summary
    return f"{summary} {_('Done by %(who)s.') % {'who': form.done_by_name()}}"


def batch_or_404(batch_id: int) -> Batch:
    return get_object_or_404(
        Batch.objects.select_related(
            "plant__genus", "location", "stage", "container_type", "created_by"
        ),
        pk=batch_id,
    )


def page_context(
    request: HttpRequest, batch: Batch, form: Any, **more: Any
) -> dict[str, Any]:
    return {
        "form": form,
        "action": request.path,
        "batch": batch,
        "name": pages.name_of(batch),
        "batch_url": pages.batch_url(batch.pk),
        **more,
    }


# ------------------------------------------------------------------- Start


def start_context(
    request: HttpRequest, plant: Plant, form: StartForm
) -> dict[str, Any]:
    return {
        "form": form,
        "action": request.path,
        "plant": plant,
        "plant_url": reverse("plant", args=[plant.pk]),
        "label": label_of(plant),
    }


def start_from(form: StartForm) -> Start:
    data = form.cleaned_data
    return Start(
        location_code=data["location"],
        stage_code=data["stage"] or None,
        count_unit=data["count_unit"],
        container_type_code=data["container_type"],
        qty=data["qty"],
        plants_per_vessel=data["plants_per_vessel"],
        occurred_at=pages.occurred_at(data["date"]),
        media_code=data["media_code"] or None,
    )


def check_step(request: HttpRequest, plant: Plant, form: StartForm) -> HttpResponse:
    """The "Check" answer: what will be saved, nothing written (AC22)."""
    data = form.cleaned_data
    context = start_context(request, plant, form)
    try:
        check_can_start(plant)
        start = start_from(form)
        check_start(start)
        check_start_reads(start, plant.status)
    except Refused as refusal:
        refused_on(form, refusal)
        return answer_refused(request, START_PAGE, START_FORM, context)
    location = Location.objects.get(pk=data["location"]).label
    container = ContainerType.objects.get(pk=data["container_type"]).label
    context["summary"] = with_done_by(
        request, form, pages.start_summary(plant, data, location, container)
    )
    if is_htmx(request):
        return render(request, START_FORM, context)
    return render(request, START_PAGE, context)


@allowed_for(Permission.LOG_WORK)
@never_cache
@require_http_methods(["GET", "POST"])
def batch_start(request: HttpRequest, plant_id: int) -> HttpResponse:
    """`/plants/<id>/batches/new/`: Start, with the check step (§5.3)."""
    plant = get_object_or_404(Plant.objects.select_related("genus"), pk=plant_id)
    if request.method != "POST":
        form = StartForm(initial=StartForm.fresh(step="check"), **done_by(request))
        return render(request, START_PAGE, start_context(request, plant, form))
    form = StartForm(request.POST, **done_by(request))
    context = start_context(request, plant, form)
    if form.is_valid():
        step = form.cleaned_data["step"]
        if step == "change":
            # HTMX swaps the form itself: send the form alone, not the page.
            return render(
                request, START_FORM if is_htmx(request) else START_PAGE, context
            )
        if step != "save":
            return check_step(request, plant, form)
        try:
            saved = start_batch(
                form.cleaned_data["operation_id"],
                signed_in_user(request),
                plant.pk,
                start_from(form),
                staff_id=form.done_by,
            )
        except Refused as refusal:
            refused_on(form, refusal)
        else:
            made = batch_or_404(saved.batch_ids[0])
            was_candidate = first_batch_promoted(plant.pk, made.created_at)
            messages.success(request, pages.started_message(made, was_candidate))
            return redirect_to(request, pages.batch_url(made.pk))
    return answer_refused(request, START_PAGE, START_FORM, context)


# --------------------------------------------------------------- the batch


def reopenable(request: HttpRequest, batch: Batch) -> bool:
    """Is there a Close this person may void? (§5.2; no button that always refuses.)"""
    close_event = last_close(batch)
    if close_event is None:
        return False
    who = standing(signed_in_user(request))
    if not may(who.role, Permission.UNDO_OWN):
        return False
    originals = list(Event.objects.filter(operation_id=close_event.operation_id))
    return can_void(who, originals)


def last_close(batch: Batch, *, voided_too: bool = False) -> Event | None:
    """The Close that closed this batch, if it is closed and still closed.

    `voided_too` is for a resent Reopen: the latest Close, voided or not.
    """
    closes = Event.objects.filter(batch_id=batch.pk, action=Action.CLOSE)
    if not voided_too:
        if batch.status != BatchStatus.CLOSED:
            return None
        closes = closes.filter(voided_by__isnull=True)
    return closes.order_by("-id").first()


def log_links(batch: Batch, role: Any) -> list[tuple[str, str]]:
    """The log buttons this person may use (§5.4): label and address."""
    actions = [
        *(WORK_ACTIONS if may(role, Permission.LOG_WORK) else ()),
        *((Action.LOSS,) if may(role, Permission.SPLIT_CLOSE_LOSS) else ()),
    ]
    return [
        (str(pages.LOG_TITLES[action]), pages.log_url(batch.pk, action))
        for action in actions
    ]


def work_buttons(batch: Batch, role: Any) -> dict[str, Any]:
    """Subculture, Quarantine, Release, Change stage and Transfer: shown only
    when they would be allowed (U1.5 §5.1, U1.6 §5.1)."""
    is_open = batch.status == BatchStatus.OPEN
    has_units = is_open and batch.live_count > 0
    may_log = may(role, Permission.LOG_WORK) and not batch.quarantined
    return {
        "can_change_stage": is_open and may_log and batch.stage_id != SEED_STAGE,
        "can_transfer": has_units and may_log,
        "stage_change_url": pages.batch_url(batch.pk, "batch_stage_change"),
        "transfer_url": pages.batch_url(batch.pk, "batch_transfer"),
        "can_subculture": has_units
        and batch.location_id == Location.LAB
        and not batch.quarantined
        and may(role, Permission.LOG_WORK),
        "can_quarantine": has_units
        and not batch.quarantined
        and may(role, Permission.SPLIT_CLOSE_LOSS),
        "can_release": is_open
        and batch.quarantined
        and may(role, Permission.RELEASE_QUARANTINE),
        "subculture_url": pages.batch_url(batch.pk, "batch_subculture"),
        "quarantine_url": pages.batch_url(batch.pk, "batch_quarantine"),
        "release_url": pages.batch_url(batch.pk, "batch_release"),
    }


@allowed_for(Permission.VIEW_PLANTS)
@never_cache
@require_safe
def batch(request: HttpRequest, batch_id: int) -> HttpResponse:
    """`/batches/<id>/`: facts, history and the buttons this person may use (§5.2)."""
    found = batch_or_404(batch_id)
    user = signed_in_user(request)
    current = standing(user)
    role = current.role
    is_open = found.status == BatchStatus.OPEN
    may_work = may(role, Permission.SPLIT_CLOSE_LOSS)
    children = list(
        Batch.objects.filter(parent_batch_id=found.pk)
        .select_related("plant")
        .order_by("plant_seq")
    )
    parent = (
        Batch.objects.select_related("plant").get(pk=found.parent_batch_id)
        if found.parent_batch_id
        else None
    )
    context = {
        "detail": pages.batch_facts(found),
        "plant_url": reverse("plant", args=[found.plant_id]),
        "plant_label": label_of(found.plant),
        "parent": parent and (pages.name_of(parent), pages.batch_url(parent.pk)),
        "line": line_link(found),
        "children": [(pages.name_of(c), pages.batch_url(c.pk)) for c in children],
        "can_split": is_open and may_work,
        "can_close": is_open and may_work and found.live_count == 0,
        "log_links": log_links(found, role) if is_open else [],
        "still_has": is_open and may_work and found.live_count > 0,
        "still_has_text": pages.count_text(found),
        "can_reopen": reopenable(request, found),
        **work_buttons(found, role),
        "split_url": pages.batch_url(found.pk, "batch_split"),
        "close_url": pages.batch_url(found.pk, "batch_close"),
        "reopen_url": pages.batch_url(found.pk, "batch_reopen"),
        "can_change_container": container_open_to(user, found, current),
        "container_url": pages.batch_url(found.pk, "batch_container"),
        "container_changes": container_changes_of(found),
        "history": pages.batch_history(
            found, parent, marks_unchecked=may(role, Permission.REVIEW_EVENTS)
        ),
        "unchecked": unchecked_here(user, current, found),
        "review_url": f"{reverse('review_queue')}?batch={found.pk}",
    }
    return render(request, "batches/batch.html", context)


def line_link(found: Batch) -> tuple[str, str]:
    """`Line of PHL001 · B001` and the address of that line (U2.1 AC11)."""
    top = found
    if found.parent_batch_id:
        top = Batch.objects.select_related("plant").get(
            pk=top_id(found.plant_id, found.pk)
        )
    return _("Line of %(batch)s") % {"batch": pages.name_of(top)}, line_url(top.pk)


def container_changes_of(found: Batch) -> Table | None:
    """The batch's "Container changes", or None when there are none (U1.11 §6)."""
    changes = container_changes(found.pk)
    return container_pages.changes_table(changes) if changes else None


def unchecked_here(user: User, current: Standing, found: Batch) -> int:
    """How many items on this batch wait for this reviewer (F17, A-8): theirs
    only, never the page history's unscoped count."""
    if not may(current.role, Permission.REVIEW_EVENTS):
        return 0
    who = reviewer_from(user, current)
    return waiting_operations(who, QueueFilter(batch_id=found.pk)).count()


# --------------------------------------------- Count, Contamination, Out, Sale, Loss


def log_context(
    request: HttpRequest, batch: Batch, form: LogForm, action: str
) -> dict[str, Any]:
    name = pages.name_of(batch)
    return page_context(
        request,
        batch,
        form,
        title=pages.log_title(action, name),
        holds=pages.holds_text(batch),
        reservations=sale_section(signed_in_user(request), batch.plant_id)
        if action == Action.SALE
        else None,
        # "All N" only fills the field; the service holds the rule (Q3 a).
        fill_all=batch.live_count if action == Action.CONTAMINATION else 0,
        stuck_text=None
        if batch.status == BatchStatus.OPEN
        else refuse("batch_not_open").message,
    )


def entry_from(action: str, form: LogForm) -> LogEntry:
    data = form.cleaned_data
    return LogEntry(
        action,
        data["qty"],
        reason_code=data.get("reason_code") or None,
        sale_channel=data.get("sale_channel") or None,
        order_id=data.get("order_id"),
        note=data["note"],
        occurred_at=pages.occurred_at(data["date"]),
        staff_id=form.done_by,
    )


def extra_words(entry: LogEntry) -> str:
    """The reason's or the sale's words in the check step; the entry is valid."""
    if entry.action in REASONED:
        return Reason.objects.get(pk=entry.reason_code).label
    if entry.action == Action.SALE:
        channel = SaleChannel.objects.get(pk=entry.sale_channel).label
        return pages.sale_extra(channel, tidy_text(entry.order_id or ""))
    return ""


def check_log_step(
    request: HttpRequest, batch: Batch, form: LogForm, action: str
) -> HttpResponse:
    """The "Check" answer: what will be saved, nothing written (AC19)."""
    context = log_context(request, batch, form, action)
    entry = entry_from(action, form)
    try:
        outcome = check_log(batch, entry)
    except Refused as refusal:
        refused_on(form, refusal)
        return answer_refused(request, LOG_PAGE, LOG_FORM, context)
    summary = pages.log_summary(batch, entry, outcome, extra_words(entry))
    context["summary"] = with_done_by(request, form, summary)
    if action == Action.SALE and short_after_sale(
        batch,
        entry.sale_channel or "",
        tidy_text(entry.order_id or ""),  # as the save will write it
        entry.qty,
        outcome.live_after,
    ):
        context["warning"] = TAKES_RESERVED
    return render(request, LOG_FORM if is_htmx(request) else LOG_PAGE, context)


def log_page(request: HttpRequest, batch_id: int, action: str) -> HttpResponse:
    """`/batches/<id>/<action>/`: log one event, with the check step (§5.3)."""
    found = batch_or_404(batch_id)
    form_class = LOG_FORMS[action]
    if request.method != "POST":
        form = form_class(initial=form_class.fresh(step="check"), **done_by(request))
        return render(request, LOG_PAGE, log_context(request, found, form, action))
    form = form_class(request.POST, **done_by(request))
    context = log_context(request, found, form, action)
    if form.is_valid():
        step = form.cleaned_data["step"]
        if step == "change":
            # HTMX swaps the form itself: send the form alone, not the page.
            return render(request, LOG_FORM if is_htmx(request) else LOG_PAGE, context)
        if step != "save":
            return check_log_step(request, found, form, action)
        entry = entry_from(action, form)
        try:
            # Never `check_log` here: a resend must reach "Already saved" first.
            log_entry(
                form.cleaned_data["operation_id"],
                signed_in_user(request),
                found.pk,
                entry,
            )
        except Refused as refusal:
            refused_on(form, refusal)
        else:
            messages.success(request, pages.done_text(batch_or_404(found.pk), entry))
            return redirect_to(request, pages.batch_url(found.pk))
    return answer_refused(request, LOG_PAGE, LOG_FORM, context)


@allowed_for(Permission.LOG_WORK)
@never_cache
@require_http_methods(["GET", "POST"])
def batch_log_work(request: HttpRequest, batch_id: int, action: str) -> HttpResponse:
    """Count, Contamination, Out and Sale: the `LOG_WORK` row."""
    if action not in WORK_ACTIONS:
        raise Http404
    return log_page(request, batch_id, action)


@allowed_for(Permission.SPLIT_CLOSE_LOSS)
@never_cache
@require_http_methods(["GET", "POST"])
def batch_loss(request: HttpRequest, batch_id: int, action: str) -> HttpResponse:
    """Loss: the `SPLIT_CLOSE_LOSS` row."""
    if action != Action.LOSS:
        raise Http404
    return log_page(request, batch_id, action)


# ------------------------------------------------------------------ Split


@allowed_for(Permission.SPLIT_CLOSE_LOSS)
@never_cache
@require_http_methods(["GET", "POST"])
def batch_split(request: HttpRequest, batch_id: int) -> HttpResponse:
    """`/batches/<id>/split/`: Split units into a new batch (§5.4)."""
    found = batch_or_404(batch_id)
    context = {
        "holds": _("%(name)s has %(held)s.")
        % {"name": pages.name_of(found), "held": pages.count_text(found)}
    }
    if request.method != "POST":
        form = SplitForm(initial=SplitForm.fresh(), **done_by(request))
        return render(
            request, SPLIT_PAGE, page_context(request, found, form, **context)
        )
    form = SplitForm(request.POST, **done_by(request))
    if form.is_valid():
        data = form.cleaned_data
        try:
            saved = split(
                data["operation_id"],
                signed_in_user(request),
                found.pk,
                data["qty"],
                data["note"],
                pages.occurred_at(data["date"]),
                staff_id=form.done_by,
            )
        except Refused as refusal:
            refused_on(form, refusal)
        else:
            return after_split(request, found, saved.batch_ids[0], data["qty"])
    context = page_context(request, found, form, **context)
    return answer_refused(request, SPLIT_PAGE, SPLIT_FORM, context)


def after_split(
    request: HttpRequest, parent: Batch, child_id: int, qty: int
) -> HttpResponse:
    """Say what was split; a parent now at 0 is offered its Close (AC15)."""
    child = batch_or_404(child_id)
    done = _("Split %(held)s into %(child)s.") % {
        "held": count_words(parent.count_unit, qty),
        "child": pages.name_of(child),
    }
    return after_work(request, parent, done)


def after_work(request: HttpRequest, parent: Batch, done: str) -> HttpResponse:
    """Say what was done to `parent`; one now at 0 is offered its Close."""
    messages.success(request, done)
    parent.refresh_from_db()
    if parent.live_count != 0:
        return redirect_to(request, pages.batch_url(parent.pk))
    messages.info(
        request,
        _("%(name)s is at 0. Close it?") % {"name": pages.name_of(parent)},
    )
    return redirect_to(request, pages.batch_url(parent.pk, "batch_close"))


# ------------------------------------------------------------------ Close


def cannot_close(batch: Batch) -> str | None:
    """Why this batch can't be closed now, in words; None when it can."""
    if batch.status != BatchStatus.OPEN:
        return refuse("batch_not_open").message
    if batch.live_count != 0:
        return said("batch_still_has", count=pages.count_text(batch)).message
    return None


@allowed_for(Permission.SPLIT_CLOSE_LOSS)
@never_cache
@require_http_methods(["GET", "POST"])
def batch_close(request: HttpRequest, batch_id: int) -> HttpResponse:
    """`/batches/<id>/close/`: Close at 0 (§5.5)."""
    found = batch_or_404(batch_id)
    ask = _("Close %(name)s? It is at 0.") % {"name": pages.name_of(found)}
    if request.method != "POST":
        form = CloseForm(initial=CloseForm.fresh(), **done_by(request))
        why = cannot_close(found)
        context = page_context(
            request, found, form, ask=ask, stuck=why is not None, stuck_text=why
        )
        return render(request, CLOSE_PAGE, context)
    form = CloseForm(request.POST, **done_by(request))
    is_stuck = False
    if form.is_valid():
        data = form.cleaned_data
        try:
            close(
                data["operation_id"],
                signed_in_user(request),
                found.pk,
                pages.occurred_at(data["date"]),
                staff_id=form.done_by,
            )
        except Refused as refusal:
            is_stuck = not refused_on(form, refusal)
        else:
            messages.success(
                request, _("%(name)s closed.") % {"name": pages.name_of(found)}
            )
            return redirect_to(request, pages.batch_url(found.pk))
    context = page_context(request, found, form, ask=ask, stuck=is_stuck)
    return answer_refused(request, CLOSE_PAGE, CLOSE_FORM, context)


# ----------------------------------------------------------------- Reopen


@allowed_for(Permission.UNDO_OWN)
@never_cache
@require_http_methods(["GET", "POST"])
def batch_reopen(request: HttpRequest, batch_id: int) -> HttpResponse:
    """`/batches/<id>/reopen/`: Reopen by voiding the Close (§5.6)."""
    found = batch_or_404(batch_id)
    # A resent POST finds its Close already voided: let `void` answer it.
    close_event = last_close(found, voided_too=request.method == "POST")
    if close_event is None:
        messages.error(request, _("This batch is not closed."))
        return redirect_to(request, pages.batch_url(found.pk))
    ask = _("Reopen %(name)s? Its Close is voided; it comes back open at 0.") % {
        "name": pages.name_of(found)
    }
    if request.method != "POST":
        form = ReopenForm(initial=ReopenForm.fresh())
        return render(request, REOPEN_PAGE, page_context(request, found, form, ask=ask))
    form = ReopenForm(request.POST)
    if form.is_valid():
        data = form.cleaned_data
        try:
            void(
                signed_in_user(request),
                close_event.pk,
                data["reason_code"] or None,
                data["note"],
                operation_id=data["operation_id"],
            )
        except Refused as refusal:
            refused_on(form, refusal)
        else:
            messages.success(
                request, _("%(name)s reopened.") % {"name": pages.name_of(found)}
            )
            return redirect_to(request, pages.batch_url(found.pk))
    context = page_context(request, found, form, ask=ask)
    return answer_refused(request, REOPEN_PAGE, REOPEN_FORM, context)


# --------------------------------------------------------- empty but open


@allowed_for(Permission.SEE_EMPTY_BATCHES)
@never_cache
@require_safe
def empty_batches(request: HttpRequest) -> HttpResponse:
    """`/batches/empty/`: open batches at 0, oldest first (§5.7)."""
    return render(
        request, "batches/empty.html", {"table": pages.empty_table(empty_but_open())}
    )
