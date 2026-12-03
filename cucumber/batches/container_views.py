"""The Change container page (U1.11 §5). Thin: the rules are in `container.py`.

Not `work_page`: this asks for no date and no "done by", and saves no event.
The step names are the same (check, change, save).
"""

from typing import Any

from django.contrib import messages
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from cucumber.accounts.permissions import Permission, allowed_for
from cucumber.accounts.views import signed_in_user
from cucumber.batches import container_pages as words
from cucumber.batches.answers import refused_on
from cucumber.batches.container import (
    ContainerChange,
    change_container,
    check_change,
    check_may_change,
)
from cucumber.batches.container_forms import ContainerForm
from cucumber.batches.pages import batch_url, name_of
from cucumber.batches.views import batch_or_404
from cucumber.core.answers import answer_refused
from cucumber.core.refusals import Refused
from cucumber.core.requests import is_htmx, redirect_to

PAGE = "batches/fix.html"  # the Void and Correct page: title, notice, form, cancel
FORM = "batches/_start_form.html"


@allowed_for(Permission.FIX_OWN_BATCH_CONTAINER)
@never_cache
@require_http_methods(["GET", "POST"])
def batch_container(request: HttpRequest, batch_id: int) -> HttpResponse:
    """`/batches/<id>/container/`: change the container, with the check step."""
    found = batch_or_404(batch_id)
    user = signed_in_user(request)
    context: dict[str, Any] = {
        "title": _("Change container"),
        "name": name_of(found),
        "event_url": batch_url(found.pk),  # the page's back and Cancel links
        "action": request.path,
    }
    try:
        check_may_change(user, found)  # before anything about the batch is shown
    except Refused as refusal:  # too late, or voided: said, with no form
        return render(request, PAGE, {**context, "blocked": refusal.message})
    context["notice"] = words.now_text(found)
    if request.method != "POST":
        form = ContainerForm(found, initial=ContainerForm.fresh(found))
        return render(request, PAGE, {**context, "form": form})
    form = ContainerForm(found, request.POST)
    context["form"] = form
    if form.is_valid():
        data = form.cleaned_data
        step = data["step"]
        if step == "change":
            return render(request, FORM if is_htmx(request) else PAGE, context)
        change = ContainerChange(
            data["container_type"],
            data.get("plants_per_vessel"),
            data["note"],
            data["seen_container_code"],
        )
        try:
            if step != "save":
                check_change(user, found.pk, change)
                context["summary"] = words.summary_text(
                    found,
                    form.label_of(change.container_type_code),
                    change.plants_per_vessel,
                    change.reason,
                )
                return render(request, FORM if is_htmx(request) else PAGE, context)
            change_container(user, found.pk, change)
        except Refused as refusal:
            if refusal.rule == "batch_container_changed":
                form = ContainerForm.reread(found, request.POST)  # Check again can work
                context["form"] = form
            refused_on(form, refusal)
        else:
            new_label = form.label_of(change.container_type_code)
            messages.success(request, words.done_text(found, new_label))
            return redirect_to(request, batch_url(found.pk))
    return answer_refused(request, PAGE, FORM, context)
