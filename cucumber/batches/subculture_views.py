"""The Subculture, Quarantine and Release pages (U1.5 design §5). Thin: read
the form, call the preview or the check for the check step and the service for
the save, shape the answer. The rules are in `events/subculture.py`.

The three pages share one flow (`work_page`): a GET shows the form, a POST is
`check` (what will be saved, nothing written), `save` or `change`. A refusal
shows under its field: htmx gets the form alone (422), a plain POST the page.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from django.contrib import messages
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from cucumber.accounts.permissions import Permission, allowed_for
from cucumber.accounts.views import signed_in_user
from cucumber.batches import pages, subculture_pages
from cucumber.batches.answers import refused_on
from cucumber.batches.forms import (
    LogForm,
    QuarantineForm,
    ReleaseForm,
    SubcultureForm,
)
from cucumber.batches.models import Batch
from cucumber.batches.views import (
    LOG_FORM,
    LOG_PAGE,
    after_work,
    batch_or_404,
    done_by,
    page_context,
    with_done_by,
)
from cucumber.core.answers import answer_refused
from cucumber.core.refusals import Refused
from cucumber.core.requests import is_htmx, redirect_to
from cucumber.events.previews import preview_subculture
from cucumber.events.subculture import (
    Session,
    check_quarantine,
    check_release,
    quarantine,
    release,
    session_batches,
    subculture_session,
)
from cucumber.references.fixed import SEED_STAGE


@dataclass(frozen=True)
class WorkPage:
    """What differs between the three pages; the flow is `work_page`'s."""

    title: str
    make_form: Callable[[HttpRequest, Batch], LogForm]
    summary: Callable[[HttpRequest, Batch, Any], str]  # the check step; may refuse
    save: Callable[[HttpRequest, Batch, Any], HttpResponse]  # may refuse


def work_page(request: HttpRequest, batch_id: int, page: WorkPage) -> HttpResponse:
    found = batch_or_404(batch_id)
    form = page.make_form(request, found)
    context = page_context(
        request,
        found,
        form,
        title=f"{page.title} {pages.name_of(found)}",
        holds=pages.holds_text(found),
        fill_all=0,
        stuck_text=None,
    )
    if request.method != "POST":
        return render(request, LOG_PAGE, context)
    if form.is_valid():
        step = form.cleaned_data["step"]
        if step == "change":
            # HTMX swaps the form itself: send the form alone, not the page.
            return render(request, LOG_FORM if is_htmx(request) else LOG_PAGE, context)
        try:
            if step != "save":
                summary = page.summary(request, found, form)
                context["summary"] = with_done_by(request, form, summary)
                return render(
                    request, LOG_FORM if is_htmx(request) else LOG_PAGE, context
                )
            # Never the check here: a resend must reach "Already saved" first.
            return page.save(request, found, form)
        except Refused as refusal:
            refused_on(form, refusal)
    return answer_refused(request, LOG_PAGE, LOG_FORM, context)


# --------------------------------------------------------------- Subculture


def subculture_form(request: HttpRequest, batch: Batch) -> SubcultureForm:
    unit = batch.count_unit
    others = done_by(request)["can_enter_for_others"]
    if request.method == "POST":
        return SubcultureForm(request.POST, unit=unit, can_enter_for_others=others)
    # A new batch starts on the parent's stage; a seed lot has none to offer (Q1 a).
    stage = None if batch.stage_id == SEED_STAGE else batch.stage_id
    # Children often share the parent's box and fill: its number, to change or clear.
    initial = SubcultureForm.fresh(
        step="check", stage=stage, plants_per_vessel=batch.plants_per_vessel
    )
    return SubcultureForm(initial=initial, unit=unit, can_enter_for_others=others)


def session_from(form: SubcultureForm) -> Session:
    data = form.cleaned_data
    return Session(
        taken=data["taken"],
        children=data["children"],
        per_child=data["per_child"],
        count_unit=data["count_unit"],
        container_type_code=data["container_type"],
        plants_per_vessel=data["plants_per_vessel"],
        media_code=data["media_code"] or None,
        stage_code=data["stage"] or None,
        thrown=data["thrown"] or 0,
        thrown_reason=data["thrown_reason"] or None,
        kept=data["kept"] or 0,
        note=data["note"],
        occurred_at=pages.occurred_at(data["date"]),
        staff_id=form.done_by,
    )


def subculture_summary(request: HttpRequest, batch: Batch, form: SubcultureForm) -> str:
    session = session_from(form)
    preview = preview_subculture(
        signed_in_user(request),
        form.cleaned_data["operation_id"],
        batch.pk,
        session,
    )
    return subculture_pages.session_summary(batch, session, preview)


def subculture_save(
    request: HttpRequest, batch: Batch, form: SubcultureForm
) -> HttpResponse:
    operation_id = form.cleaned_data["operation_id"]
    subculture_session(
        operation_id, signed_in_user(request), batch.pk, session_from(form)
    )
    # Read from the database, so a resend names the same batches (F8).
    made = list(session_batches(operation_id).select_related("plant"))
    done = subculture_pages.session_done(batch_or_404(batch.pk), made)
    return after_work(request, batch, done)


SUBCULTURE = WorkPage(
    "Subculture", subculture_form, subculture_summary, subculture_save
)


@allowed_for(Permission.LOG_WORK)
@never_cache
@require_http_methods(["GET", "POST"])
def batch_subculture(request: HttpRequest, batch_id: int) -> HttpResponse:
    """`/batches/<id>/subculture/`: a subculture session (§5.2)."""
    return work_page(request, batch_id, SUBCULTURE)


# --------------------------------------------------------------- Quarantine


def plain_form(form_class: type[LogForm]) -> Callable[[HttpRequest, Batch], LogForm]:
    def make(request: HttpRequest, batch: Batch) -> LogForm:
        if request.method == "POST":
            return form_class(request.POST, **done_by(request))
        return form_class(initial=form_class.fresh(step="check"), **done_by(request))

    return make


def quarantine_summary(request: HttpRequest, batch: Batch, form: QuarantineForm) -> str:
    data = form.cleaned_data
    _, outcome = check_quarantine(
        batch, data["qty"], data["note"], pages.occurred_at(data["date"])
    )
    return subculture_pages.quarantine_summary(batch, data["qty"], outcome)


def quarantine_save(
    request: HttpRequest, batch: Batch, form: QuarantineForm
) -> HttpResponse:
    data = form.cleaned_data
    saved = quarantine(
        data["operation_id"],
        signed_in_user(request),
        batch.pk,
        data["qty"],
        data["note"],
        pages.occurred_at(data["date"]),
        staff_id=form.done_by,
    )
    done = subculture_pages.quarantine_done(batch_or_404(saved.batch_ids[0]))
    return after_work(request, batch, done)


QUARANTINE = WorkPage(
    "Quarantine", plain_form(QuarantineForm), quarantine_summary, quarantine_save
)


@allowed_for(Permission.SPLIT_CLOSE_LOSS)
@never_cache
@require_http_methods(["GET", "POST"])
def batch_quarantine(request: HttpRequest, batch_id: int) -> HttpResponse:
    """`/batches/<id>/quarantine/`: move units into a quarantined batch (§5.4)."""
    return work_page(request, batch_id, QUARANTINE)


# ------------------------------------------------------------------ Release


def release_summary(request: HttpRequest, batch: Batch, form: ReleaseForm) -> str:
    check_release(batch, form.cleaned_data["note"])
    return subculture_pages.release_summary(batch)


def release_save(request: HttpRequest, batch: Batch, form: ReleaseForm) -> HttpResponse:
    data = form.cleaned_data
    release(
        data["operation_id"],
        signed_in_user(request),
        batch.pk,
        data["note"],
        pages.occurred_at(data["date"]),
        staff_id=form.done_by,
    )
    messages.success(request, subculture_pages.release_done(batch_or_404(batch.pk)))
    return redirect_to(request, pages.batch_url(batch.pk))


RELEASE = WorkPage("Release", plain_form(ReleaseForm), release_summary, release_save)


@allowed_for(Permission.RELEASE_QUARANTINE)
@never_cache
@require_http_methods(["GET", "POST"])
def batch_release(request: HttpRequest, batch_id: int) -> HttpResponse:
    """`/batches/<id>/release/`: clear a batch's quarantine (§5.4)."""
    return work_page(request, batch_id, RELEASE)
