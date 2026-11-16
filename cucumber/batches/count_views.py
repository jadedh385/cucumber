"""The Collection count page (U1.7 design §5). Thin: read the form, call the
preview for the check step and the service for the save, shape the answer.
The rules are in `events/counts.py`; the words in `count_pages.py`.
"""

import uuid
from collections.abc import Sequence
from typing import Any

from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from cucumber.accounts.permissions import Permission, allowed_for
from cucumber.accounts.views import signed_in_user
from cucumber.batches import count_pages, pages
from cucumber.batches.forms import CountSheetForm
from cucumber.batches.models import Batch, BatchStatus
from cucumber.batches.views import done_by, with_done_by
from cucumber.core.answers import answer_refused, refused_on
from cucumber.core.dates import bangkok_today
from cucumber.core.refusals import Refused
from cucumber.core.requests import is_htmx, redirect_to
from cucumber.events.counts import (
    CountSheet,
    SheetRow,
    count_sheet,
    sheet_rows,
    write_count_sheet,
)
from cucumber.events.models import Event
from cucumber.events.previews import preview_counts
from cucumber.references.fixed import Action

SHEET_PAGE = "batches/count_sheet.html"
SHEET_FORM = "batches/_count_sheet_form.html"


def sheet_of(form: CountSheetForm) -> CountSheet:
    data = form.cleaned_data
    return CountSheet(
        form.counts(), pages.occurred_at(data["date"]), staff_id=form.done_by
    )


def sheet_context(
    request: HttpRequest, form: CountSheetForm, rows: Sequence[SheetRow]
) -> dict[str, Any]:
    return {
        "form": form,
        "action": request.path,
        "groups": count_pages.groups(form, rows),
        "overdue": count_pages.overdue_text(sum(row.is_overdue for row in rows)),
    }


def done_context(request: HttpRequest) -> dict[str, Any]:
    """`?done=<operation id>`: what that operation saved (§5.3).

    Only the operation's own Counts are read, never ids from the query string
    (sec L1); an id that isn't a UUID or saved nothing shows nothing.
    """
    try:
        operation_id = uuid.UUID(request.GET.get("done", ""))
    except ValueError:
        return {}
    counted = Event.objects.filter(operation_id=operation_id, action=Action.COUNT)
    ids = set(counted.values_list("batch_id", flat=True))
    if not ids:
        return {}
    at_zero = Batch.objects.filter(
        pk__in=ids, status=BatchStatus.OPEN, live_count=0
    ).select_related("plant")
    return {
        "saved": count_pages.saved_text(len(ids)),
        "at_zero": count_pages.at_zero_links(list(at_zero.order_by("id"))),
    }


def check_step(
    request: HttpRequest, form: CountSheetForm, context: dict[str, Any]
) -> HttpResponse:
    """What will be saved: the real write, rolled back (AC6)."""
    sheet = sheet_of(form)
    by = signed_in_user(request)
    lines = preview_counts(
        by,
        lambda: write_count_sheet(form.cleaned_data["operation_id"], by, sheet),
    )
    head = count_pages.check_head(lines, form.cleaned_data["date"])
    context["summary"] = with_done_by(request, form, head)
    context["lines"] = [count_pages.check_line(line) for line in lines]
    return render(request, SHEET_FORM if is_htmx(request) else SHEET_PAGE, context)


def save_step(request: HttpRequest, form: CountSheetForm) -> HttpResponse:
    # Never the check here: a resend must reach "Already saved" first.
    saved = count_sheet(
        form.cleaned_data["operation_id"], signed_in_user(request), sheet_of(form)
    )
    return redirect_to(request, f"{reverse('count_sheet')}?done={saved.operation_id}")


@allowed_for(Permission.LOG_WORK)
@never_cache
@require_http_methods(["GET", "POST"])
def collection_count(request: HttpRequest) -> HttpResponse:
    """`/batches/count/`: the monthly Collection count (§5.1)."""
    today = bangkok_today()
    rows = sheet_rows(today)
    others = done_by(request)["can_enter_for_others"]
    if request.method != "POST":
        form = CountSheetForm(
            initial=CountSheetForm.fresh(step="check", date=today),
            rows=rows,
            can_enter_for_others=others,
        )
        context = sheet_context(request, form, rows) | done_context(request)
        return render(request, SHEET_PAGE, context)
    form = CountSheetForm(request.POST, rows=rows, can_enter_for_others=others)
    context = sheet_context(request, form, rows)
    if form.is_valid():
        step = form.cleaned_data["step"]
        if step == "change":
            return render(
                request, SHEET_FORM if is_htmx(request) else SHEET_PAGE, context
            )
        try:
            if step == "save":
                return save_step(request, form)
            return check_step(request, form, context)
        except Refused as refusal:
            refused_on(form, refusal)
    return answer_refused(request, SHEET_PAGE, SHEET_FORM, context)
