"""The list pages (U0.10b design §3, §4). Thin: read the form, call a writer,
shape the answer.

Every change goes through U0.9's writers, called without `via`. A save
says "Saved." and goes to the item's page: a 302, or to htmx a 204 with
`HX-Redirect`. A refusal shows by its field: htmx gets the form alone (422),
a plain POST the whole page (200). A refusal with no field goes back to the
item's page as a message (on Add, on top of the form). An unknown list or
item, a fixed list, or Add on a
list that takes no new code is the 404 page.
"""

from collections.abc import Callable
from typing import Any

from django.contrib import messages
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import render
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import (
    require_http_methods,
    require_POST,
    require_safe,
)

from cucumber.accounts.permissions import Permission, allowed_for
from cucumber.accounts.views import signed_in_user
from cucumber.core.refusals import Refused
from cucumber.core.requests import is_htmx, redirect_to
from cucumber.references import pages
from cucumber.references.forms import (
    AddItemForm,
    LabelForm,
    SubcultureDaysForm,
    SwitchOffForm,
    SwitchOnForm,
)
from cucumber.references.lists import LIST_RULES, Change, ListName
from cucumber.references.pages import can, item_url
from cucumber.references.reading import TABLES, Item, item
from cucumber.references.services import (
    add_item,
    add_named,
    edit_label,
    set_subculture_days,
    switch_off,
    switch_on,
)

EDIT = Permission.EDIT_REFERENCE_LISTS
ITEM_PAGE = "references/item.html"
ADD_PAGE = "references/item_new.html"
ListForm = AddItemForm | LabelForm | SubcultureDaysForm | SwitchOffForm | SwitchOnForm


def editable(list_name: str) -> ListName:
    """One of the five lists the Admin edits, or the 404 page."""
    if list_name not in TABLES:
        raise Http404
    return ListName(list_name)


def item_of(list_name: str, code: str) -> tuple[ListName, Item]:
    name = editable(list_name)
    found = item(name, code)
    if found is None:
        raise Http404
    return name, found


def refused_on(form: ListForm, refusal: Refused) -> None:
    """Under its field (escaped), or on top of the form: a rule with no field,
    or a field this form leaves out (a made key has no Code box)."""
    field = form.REFUSAL_FIELDS.get(refusal.rule)
    form.add_error(field if field in form.fields else None, refusal.message)


# ------------------------------------------------------------- the Lists page


@allowed_for(EDIT)
@require_safe
def lists(request: HttpRequest) -> HttpResponse:
    """`/lists/`: one section per list, in the design's order (AC27)."""
    return render(request, "references/lists.html", {"sections": pages.sections()})


# ------------------------------------------------------------------ Add


@allowed_for(EDIT)
@never_cache
@require_http_methods(["GET", "POST"])
def list_item_new(request: HttpRequest, list_name: str) -> HttpResponse:
    """Add an item to a list (AC28)."""
    name = editable(list_name)
    if not can(name, Change.ADD):
        raise Http404
    form = AddItemForm(name, request.POST if request.method == "POST" else None)
    key_made = LIST_RULES[name].key_made
    context = {
        "name": name,
        "title": pages.TITLES[name],
        "form": form,
        "key_made": key_made,
    }
    if request.method != "POST":
        return render(request, ADD_PAGE, context)
    if form.is_valid():
        try:
            by, label = signed_in_user(request), form.cleaned_data["label"]
            added = (
                add_named(by, name, label)
                if key_made
                else add_item(by, name, form.cleaned_data["code"], label)
            )
        except Refused as refusal:
            refused_on(form, refusal)
        else:
            messages.success(request, _("Saved."))
            return redirect_to(request, item_url(name, added.code))
    return answer_refused(request, ADD_PAGE, "references/_add_form.html", context)


def answer_refused(
    request: HttpRequest, page: str, fragment: str, context: dict[str, Any]
) -> HttpResponse:
    """htmx: the form alone, 422; a plain POST: the whole page, 200."""
    if is_htmx(request):
        return render(request, fragment, context, status=422)
    return render(request, page, context)


# ---------------------------------------------------------- the item page


def item_context(
    name: ListName, found: Item, **forms_given: ListForm
) -> dict[str, Any]:
    """The item page: its facts and the forms its list allows (§4)."""
    return {
        "name": name,
        "found": found,
        "detail": pages.item_detail(name, found),
        "change_title": _("Change name")
        if name is ListName.GENERA
        else _("Change label"),
        "label_url": item_url(name, found.code, "label"),
        "label_form": forms_given.get("label_form")
        or LabelForm(name, initial={"label": found.label}),
        "days_url": item_url(name, found.code, "days"),
        "days_form": forms_given.get("days_form")
        or (
            SubcultureDaysForm(initial={"days": found.subculture_days})
            if can(name, Change.SUBCULTURE_DAYS)
            else None
        ),
        "can_switch": can(name, Change.SWITCH_OFF),
        "off_url": item_url(name, found.code, "off"),
        "off_form": forms_given.get("off_form") or SwitchOffForm(),
        "on_url": item_url(name, found.code, "on"),
        "on_form": forms_given.get("on_form") or SwitchOnForm(),
    }


@allowed_for(EDIT)
@never_cache
@require_safe
def list_item(request: HttpRequest, list_name: str, code: str) -> HttpResponse:
    """An item: its label, code and state, and the forms below (AC29, AC30)."""
    name, found = item_of(list_name, code)
    return render(request, ITEM_PAGE, item_context(name, found))


def item_saved_or_refused(
    request: HttpRequest,
    name: ListName,
    found: Item,
    form: ListForm,
    write: Callable[[], object],
    form_key: str,
    fragment: str,
) -> HttpResponse:
    """Run `write` once the form is read; answer as design §4 says."""
    url = item_url(name, found.code)
    if form.is_valid():
        try:
            write()
        except Refused as refusal:
            if refusal.rule not in form.REFUSAL_FIELDS:
                messages.error(request, refusal.message)
                return redirect_to(request, url)
            refused_on(form, refusal)
        else:
            messages.success(request, _("Saved."))
            return redirect_to(request, url)
    context = item_context(name, found, **{form_key: form})
    return answer_refused(request, ITEM_PAGE, fragment, context)


@allowed_for(EDIT)
@require_POST
def list_item_label(request: HttpRequest, list_name: str, code: str) -> HttpResponse:
    name, found = item_of(list_name, code)
    form = LabelForm(name, request.POST)
    return item_saved_or_refused(
        request,
        name,
        found,
        form,
        lambda: edit_label(
            signed_in_user(request), name, found.code, form.cleaned_data["label"]
        ),
        "label_form",
        "references/_label_form.html",
    )


@allowed_for(EDIT)
@require_POST
def list_item_days(request: HttpRequest, list_name: str, code: str) -> HttpResponse:
    name, found = item_of(list_name, code)
    if not can(name, Change.SUBCULTURE_DAYS):
        raise Http404
    form = SubcultureDaysForm(request.POST)
    return item_saved_or_refused(
        request,
        name,
        found,
        form,
        lambda: set_subculture_days(
            signed_in_user(request), found.code, form.cleaned_data["days"]
        ),
        "days_form",
        "references/_days_form.html",
    )


@allowed_for(EDIT)
@require_POST
def list_item_off(request: HttpRequest, list_name: str, code: str) -> HttpResponse:
    name, found = item_of(list_name, code)
    form = SwitchOffForm(request.POST)
    return item_saved_or_refused(
        request,
        name,
        found,
        form,
        lambda: switch_off(signed_in_user(request), name, found.code, form.reason()),
        "off_form",
        "references/_switch_form.html",
    )


@allowed_for(EDIT)
@require_POST
def list_item_on(request: HttpRequest, list_name: str, code: str) -> HttpResponse:
    name, found = item_of(list_name, code)
    return item_saved_or_refused(
        request,
        name,
        found,
        SwitchOnForm(request.POST),
        lambda: switch_on(signed_in_user(request), name, found.code),
        "on_form",
        "references/_switch_form.html",
    )
