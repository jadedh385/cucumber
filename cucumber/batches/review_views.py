"""The review page `/review/` (U1.8 §5.1). Thin: read the forms, call the queue
and `review_items`, shape the answer. The rules are in `events/reviews.py`,
the words in `review_pages.py`.
"""

from datetime import timedelta
from typing import Any
from urllib.parse import urlencode

from django.contrib import messages
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from cucumber.accounts.permissions import Permission, allowed_for, standing
from cucumber.accounts.views import signed_in_user
from cucumber.batches import pages, review_pages
from cucumber.batches.fix_views import correctable
from cucumber.batches.review_forms import (
    MarkForm,
    QueueFilterForm,
    address,
    queue_url,
)
from cucumber.core.answers import answer_refused
from cucumber.core.dates import bangkok_today, iso_week
from cucumber.core.refusals import Refused, message_for
from cucumber.core.requests import redirect_to
from cucumber.events.models import Event
from cucumber.events.reviews import (
    queue_items,
    review_items,
    reviewer_from,
    waiting_operations,
    waiting_totals,
)

REVIEW_PAGE = "batches/review.html"
REVIEW_LIST = "batches/_review_list.html"


def week_url(form: QueueFilterForm, days_back: int) -> str:
    """The queue for the week `days_back` days ago, the other filters kept."""
    today = bangkok_today()
    monday = today - timedelta(days=today.isoweekday() - 1 + days_back)
    return address({**form.query(page=None), "week": iso_week(monday)})


def page_links(
    form: QueueFilterForm, matching: int, number: int
) -> list[tuple[int, str]]:
    """A link to every other page, when there is more than one."""
    if matching <= review_pages.PAGE_SIZE:
        return []
    return [
        (n, address(form.query(page=n)))
        for n in range(1, review_pages.last_page(matching) + 1)
        if n != number
    ]


def queue_context(
    request: HttpRequest, form: QueueFilterForm, errors: list[str]
) -> dict[str, Any]:
    user = signed_in_user(request)
    current = standing(user)
    who = reviewer_from(user, current)
    filters = form.filters()
    matching, waiting = waiting_totals(who, filters)
    number = min(form.page_number, review_pages.last_page(matching))
    start = (number - 1) * review_pages.PAGE_SIZE
    rows = waiting_operations(who, filters)[start : start + review_pages.PAGE_SIZE]
    items = queue_items(who, [row["operation_id"] for row in rows])
    batches = {event.batch_id for item in items for event in item.events}
    differences = review_pages.differences_of(
        Event.objects.effective_events_of(batches)
    )
    back = urlencode(form.query())
    page_rows = [
        review_pages.row_of(
            item,
            differences,
            back,
            len(item.events) == 1 and correctable(current, item.events[0], item.events),
        )
        for item in items
    ]
    batch = form.chosen_batch
    return {
        "form": form,
        "rows": page_rows,
        "counts": review_pages.counts_text(matching, waiting),
        "has_bad_filter": form.has_bad_filter,
        "errors": errors,
        "batch_name": pages.name_of(batch) if batch else "",
        "clear_batch_url": address(form.query(batch=None, page=None)),
        "this_week_url": week_url(form, 0),
        "last_week_url": week_url(form, 7),
        "page_links": page_links(form, matching, number),
        "action": request.get_full_path(),
    }


def names_of(skipped: list[str]) -> dict[str, str]:
    """Plain text for each skipped item (never `mark_safe`d), in one query."""
    found: dict[str, list[Event]] = {}
    for event in (
        Event.objects.filter(operation_id__in=skipped)
        .select_related("batch__plant")
        .order_by("id")
    ):
        found.setdefault(str(event.operation_id), []).append(event)
    return {key: review_pages.entry_name(events) for key, events in found.items()}


def refused_page(request: HttpRequest, errors: list[str]) -> HttpResponse:
    form = QueueFilterForm(request.GET)
    return answer_refused(
        request, REVIEW_PAGE, REVIEW_LIST, queue_context(request, form, errors)
    )


def mark(request: HttpRequest) -> HttpResponse:
    """POST: mark the posted items checked, then back to the same filters (F9)."""
    form = MarkForm(request.POST)
    if not form.is_valid():
        return refused_page(
            request, [str(e) for errs in form.errors.values() for e in errs]
        )
    ids = form.operation_ids()
    if not ids:
        return refused_page(request, [_("Tick at least one entry.")])
    try:
        done = review_items(signed_in_user(request), ids)
    except Refused as refusal:
        # Never says which: an entry that doesn't exist and one that isn't the
        # reviewer's get the same words (S-1).
        is_scope = refusal.rule == "review_not_allowed"
        words = message_for("review_item_unknown") if is_scope else refusal.message
        return refused_page(request, [words])
    skipped = [str(i) for i in (*done.already, *done.voided)]
    messages.success(
        request, review_pages.done_text(done, names_of(skipped) if skipped else {})
    )
    return redirect_to(request, queue_url(request.GET))


@allowed_for(Permission.REVIEW_EVENTS)
@never_cache
@require_http_methods(["GET", "POST"])
def review_queue(request: HttpRequest) -> HttpResponse:
    """`/review/`: what waits for this reviewer, and the marks (§5.1)."""
    if request.method == "POST":
        return mark(request)
    form = QueueFilterForm(request.GET)
    return render(request, REVIEW_PAGE, queue_context(request, form, []))
