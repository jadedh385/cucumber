"""The event page and the Void and Correct pages (U1.4b §5). Thin: read the
form, call `preview_*` for the check step or the service for the save, shape
the answer. The rules are in `events/services.py` and `events/permissions.py`.
"""

from collections.abc import Sequence
from typing import Any
from urllib.parse import urlencode

from django.contrib import messages
from django.http import Http404, HttpRequest, HttpResponse, QueryDict
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_safe

from cucumber.accounts.permissions import (
    Permission,
    Role,
    Standing,
    allowed_for,
    may,
    standing,
)
from cucumber.accounts.views import signed_in_user
from cucumber.batches import fix_pages, pages
from cucumber.batches.answers import refused_on
from cucumber.batches.forms import CorrectForm, FixForm, VoidForm
from cucumber.batches.models import BatchStatus
from cucumber.batches.review_forms import EventReviewForm, QueueFilterForm, queue_url
from cucumber.core.answers import answer_refused
from cucumber.core.dates import BANGKOK
from cucumber.core.refusals import Refused
from cucumber.core.requests import is_htmx, redirect_to
from cucumber.events.models import Action, Event
from cucumber.events.permissions import can_void, check_correction, people_on
from cucumber.events.previews import preview_correction, preview_void
from cucumber.events.reviews import may_review, review_items, reviewer_from
from cucumber.events.services import Restated, correct, void

FIX_PAGE = "batches/fix.html"
FIX_FORM = "batches/_start_form.html"
EVENT_PAGE = "batches/event.html"


def event_or_404(event_id: int) -> Event:
    return get_object_or_404(
        Event.objects.select_related(
            "batch__plant__genus",
            "staff",
            "recorded_by",
            "reason",
            "sale_channel",
        ),
        pk=event_id,
    )


def is_voided(event: Event) -> bool:
    return Event.objects.filter(voids_event_id=event.pk).exists()


def operation_of(event: Event) -> list[Event]:
    return list(Event.objects.filter(operation_id=event.operation_id).order_by("id"))


def void_allowed(request: HttpRequest, event: Event) -> bool:
    """§5.2: no button that always refuses."""
    if event.action == Action.VOID or is_voided(event):
        return False
    is_close = event.action == Action.CLOSE
    if event.batch.status != BatchStatus.OPEN and not is_close:
        return False
    who = standing(signed_in_user(request))
    return may(who.role, Permission.UNDO_OWN) and can_void(who, operation_of(event))


def correctable(who: Standing, event: Event, operation: Sequence[Event]) -> bool:
    """Whether `who` may correct this entry: no queries, so the review page can
    ask it of every item (F19)."""
    if (
        event.action in fix_pages.NOT_CORRECTABLE
        or event.batch.status != BatchStatus.OPEN
    ):
        return False
    if not may(who.role, Permission.VOID_OR_CORRECT):
        return False
    try:
        check_correction(who, operation)
    except Refused:
        return False
    return True


def correct_allowed(request: HttpRequest, event: Event) -> bool:
    who = standing(signed_in_user(request))
    return not is_voided(event) and correctable(who, event, operation_of(event))


# ---------------------------------------------------------------- the event


def checked_words(found: Event) -> tuple[str, str]:
    """`Checked by Mali, 17 Nov 2026` and its note; ("", "") when not checked (F18)."""
    mark = found.reviews.select_related("reviewer").first()
    if mark is None:
        return "", ""
    day = date_format(timezone.localtime(mark.reviewed_at, BANGKOK), "j M Y")
    words = _("Checked by %(who)s, %(day)s") % {
        "who": pages.who_text(mark.reviewer),
        "day": day,
    }
    return words, mark.note


def event_context(
    request: HttpRequest, found: Event, mark_form: EventReviewForm | None = None
) -> dict[str, Any]:
    user = signed_in_user(request)
    who = standing(user)
    shows_checked = may(who.role, Permission.REVIEW_EVENTS)
    fixes = [
        *Event.objects.filter(voids_event_id=found.pk).select_related(
            "staff", "reason"
        ),
    ]
    corrections = list(
        Event.objects.filter(corrects_event_id=found.pk)
        .select_related("staff", "reason")
        .order_by("-id")
    )
    can_fix = void_allowed(request, found)
    is_undo = can_fix and who.role != Role.ADMIN and who.user_id in people_on([found])
    checked, note = checked_words(found) if shows_checked else ("", "")
    can_mark = (
        shows_checked
        and not checked
        and not fixes
        and may_review(reviewer_from(user, who), found)
    )
    return {
        "detail": fix_pages.event_facts(found, shows_checked=shows_checked),
        "batch_url": pages.batch_url(found.batch_id),
        "name": pages.name_of(found.batch),
        "shows_checked": shows_checked,
        "checked": checked,
        "checked_note": note,
        "mark_form": mark_form or (EventReviewForm() if can_mark else None),
        "review_url": reverse("event_review", args=[found.pk]),
        "voided": fixes and fix_pages.fix_line("Voided", fixes[0]),
        "corrected": corrections and fix_pages.fix_line("Corrected", corrections[0]),
        "can_void": can_fix,
        "can_correct": correct_allowed(request, found),
        "is_undo": is_undo,
        "void_url": reverse("event_void", args=[found.pk]),
        "correct_url": reverse("event_correct", args=[found.pk]),
    }


@allowed_for(Permission.VIEW_PLANTS)
@never_cache
@require_safe
def event(request: HttpRequest, event_id: int) -> HttpResponse:
    """`/events/<id>/`: the entry's facts and the fixes this person may make (§5.2)."""
    return render(request, EVENT_PAGE, event_context(request, event_or_404(event_id)))


@allowed_for(Permission.REVIEW_EVENTS)
@never_cache
@require_http_methods(["POST"])
def event_review(request: HttpRequest, event_id: int) -> HttpResponse:
    """`/events/<id>/review/`: mark this entry checked, with an optional note (F10).

    The same service and scope as the queue: an entry the reviewer may not
    check is refused there, whatever form was shown.
    """
    found = event_or_404(event_id)
    form = EventReviewForm(request.POST)
    if form.is_valid():
        try:
            review_items(
                signed_in_user(request), [found.operation_id], form.cleaned_data["note"]
            )
        except Refused as refusal:
            refused_on(form, refusal)
        else:
            return redirect_to(request, reverse("event", args=[found.pk]))
    return render(request, EVENT_PAGE, event_context(request, found, form))


# ------------------------------------------------------- Void and Correct


def fix_context(
    request: HttpRequest, found: Event, form: FixForm, **more: Any
) -> dict[str, Any]:
    name = pages.name_of(found.batch)
    return {
        "form": form,
        "action": request.path,
        "batch_url": pages.batch_url(found.batch_id),
        "event_url": reverse("event", args=[found.pk]),
        "name": name,
        **more,
    }


def fix_answer(request: HttpRequest, context: dict[str, Any]) -> HttpResponse:
    """The page, or to htmx the form alone."""
    return render(request, FIX_FORM if is_htmx(request) else FIX_PAGE, context)


def done(
    request: HttpRequest, found: Event, words: str, return_url: str | None = None
) -> HttpResponse:
    messages.success(request, words)
    return redirect_to(request, return_url or pages.batch_url(found.batch_id))


def way_back(request: HttpRequest) -> dict[str, Any]:
    """Where Correct returns to when it came from the queue (F20, A-2).

    `back` is read as the queue's query string and rebuilt from its valid
    filters, never used as an address; without it, nothing is added.
    """
    source = request.POST if request.method == "POST" else request.GET
    if "back" not in source:
        return {}
    query = QueryDict(source["back"])
    return {
        "back": urlencode(QueueFilterForm(query).query()),
        "return_url": queue_url(query),
    }


def reason_of(form: FixForm) -> str:
    return str(form.cleaned_data["reason_code"])


# --------------------------------------------------------------------- Void


@allowed_for(Permission.UNDO_OWN)
@never_cache
@require_http_methods(["GET", "POST"])
def event_void(request: HttpRequest, event_id: int) -> HttpResponse:
    """`/events/<id>/void/`: void an entry, with the check step (§5.3)."""
    found = event_or_404(event_id)
    if found.action == Action.VOID:
        raise Http404
    title = pages.entry_text(found)
    more = {"title": f"Void {title}", "notice": fix_pages.sale_words([found])}
    if request.method != "POST":
        form = VoidForm(initial=VoidForm.fresh(step="check"))
        return render(request, FIX_PAGE, fix_context(request, found, form, **more))
    form = VoidForm(request.POST)
    context = fix_context(request, found, form, **more)
    if form.is_valid():
        step = form.cleaned_data["step"]
        if step == "change":
            return fix_answer(request, context)
        user = signed_in_user(request)
        operation_id = form.cleaned_data["operation_id"]
        reason, note = reason_of(form) or None, form.cleaned_data["note"]
        try:
            if step != "save":
                preview = preview_void(user, operation_id, found.pk, reason, note)
                context["summary"] = fix_pages.void_summary(preview)
                return fix_answer(request, context)
            # Never a preview here: a resend must reach "Already saved" first.
            void(user, found.pk, reason, note, operation_id=operation_id)
        except Refused as refusal:
            refused_on(form, refusal)
        else:
            found.batch.refresh_from_db()
            return done(request, found, fix_pages.void_done(found.batch))
    return answer_refused(request, FIX_PAGE, FIX_FORM, context)


# ------------------------------------------------------------------ Correct


def correct_shape(found: Event) -> fix_pages.Shape:
    effective = Event.objects.effective_events(found.batch_id)
    current = next((each for each in effective if each.id == found.pk), None)
    if current is None:  # not counted any more: nothing left to correct
        raise Http404
    return fix_pages.shape_of(found, current)


def restated_from(shape: fix_pages.Shape, form: CorrectForm) -> Restated:
    """Only what the form changed; a value left as it is means "keep" (F8)."""
    data = form.cleaned_data
    stage = data.get("stage") or None
    return Restated(
        **{
            shape.field: data["qty"]
            if data.get("qty") not in (None, shape.qty)
            else None
        },
        stage_to=stage if shape.has_stage and stage != shape.stage else None,
        occurred_at=fix_pages.moved_to(shape, data["date"]),
    )


def correct_form_for(
    shape: fix_pages.Shape, data: Any = None, **initial: Any
) -> CorrectForm:
    start = {"qty": shape.qty, "date": shape.day, "stage": shape.stage}
    return CorrectForm(
        data,
        initial=CorrectForm.fresh(**start, **initial) if data is None else None,
        qty_label=shape.label,
        least=shape.least,
        has_stage=shape.has_stage,
        has_qty=shape.has_qty,
    )


@allowed_for(Permission.VOID_OR_CORRECT)
@never_cache
@require_http_methods(["GET", "POST"])
def event_correct(request: HttpRequest, event_id: int) -> HttpResponse:
    """`/events/<id>/correct/`: restate an entry's values, check step first (§5.4)."""
    found = event_or_404(event_id)
    if found.action in fix_pages.NOT_CORRECTABLE or is_voided(found):
        raise Http404
    shape = correct_shape(found)
    title = pages.entry_text(found)
    more = {
        "title": f"Correct {title}",
        "notice": fix_pages.sale_words([found]),
        **way_back(request),
    }
    if request.method != "POST":
        form = correct_form_for(shape, step="check")
        return render(request, FIX_PAGE, fix_context(request, found, form, **more))
    form = correct_form_for(shape, request.POST)
    context = fix_context(request, found, form, **more)
    if form.is_valid():
        step = form.cleaned_data["step"]
        if step == "change":
            return fix_answer(request, context)
        user = signed_in_user(request)
        operation_id = form.cleaned_data["operation_id"]
        note = form.cleaned_data["note"]
        changes = restated_from(shape, form)
        reason = changes.reason_code
        try:
            if step != "save":
                preview = preview_correction(
                    user, operation_id, found.pk, reason, changes, note
                )
                context["summary"] = fix_pages.correct_summary(
                    preview, found, shape, form.cleaned_data
                )
                return fix_answer(request, context)
            correct(
                user,
                found.pk,
                reason,
                **vars_of(changes),
                note=note,
                operation_id=operation_id,
            )
        except Refused as refusal:
            refused_on(form, refusal)
        else:
            found.batch.refresh_from_db()
            return done(
                request,
                found,
                fix_pages.correct_done(found.batch),
                more.get("return_url"),
            )
    return answer_refused(request, FIX_PAGE, FIX_FORM, context)


def vars_of(changes: Restated) -> dict[str, Any]:
    """The `correct` keywords for these changes (its own names)."""
    return {
        name: getattr(changes, name)
        for name in (
            "qty_in", "qty_out", "counted_qty", "media_code", "stage_to", "occurred_at",
        )
    }  # fmt: skip
