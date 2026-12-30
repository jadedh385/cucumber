"""The plant pages (U1.1 design §3–§5, §10). Thin: read the form, call a
service, shape the answer.

A save says what happened and goes to the plant's page: a 302, or to htmx a
204 with `HX-Redirect`. A refusal shows by its field: htmx gets the form alone
(422), a plain POST the whole page (200). Role refusals are `NotAllowed`, a
403 that no view catches.
"""

from typing import Any

from django.contrib import messages
from django.contrib.auth.models import User
from django.core.paginator import Paginator
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_safe

from cucumber.accounts.permissions import (
    Permission,
    allowed_for,
    may,
    require,
    standing,
)
from cucumber.accounts.views import signed_in_user
from cucumber.batches.availability import sellable_detail
from cucumber.batches.line import plant_lines
from cucumber.batches.line_pages import lines_table
from cucumber.batches.models import Batch
from cucumber.batches.pages import plant_batches
from cucumber.core.answers import answer_refused, refused_on
from cucumber.core.kit import Table
from cucumber.core.refusals import Refused
from cucumber.core.requests import is_htmx, redirect_to
from cucumber.ids.formats import plant_id
from cucumber.plants import pages
from cucumber.plants.availability_pages import availability_section
from cucumber.plants.forms import CorrectForm, MoveForm, RegisterForm
from cucumber.plants.lifecycle import (
    Move,
    StatusChange,
    change_status,
    check_open,
    moves_for,
    permission_for,
    preview_sku,
)
from cucumber.plants.models import Plant, PlantStatus
from cucumber.plants.search import (
    LISTED_STATUSES,
    likely_duplicates,
    search_plants,
)
from cucumber.plants.services import (
    GenusWordRefused,
    NameTaken,
    NewPlant,
    PlantChanges,
    PlantField,
    correct_plant,
    fields_open_to,
    may_add_plants,
    register_plant,
    saved_a_moment_ago,
    tidy_text,
)
from cucumber.reservations.pages import plant_section

# U1.3 §5.1: where Start is offered (the service refuses the rest).
BATCH_STATUSES = (PlantStatus.CANDIDATE, PlantStatus.COLLECTION, PlantStatus.PORTFOLIO)
PAGE_SIZE = 50
MOST_SEARCH_SHOWN = 200
NEW_PAGE = "plants/new.html"
EDIT_PAGE = "plants/edit.html"
NEW_FORM = "plants/_new_form.html"
EDIT_FORM = "plants/_edit_form.html"
MOVE_PAGE = "plants/move.html"
MOVE_FORM = "plants/_move_form.html"
FIELD_NAMES = tuple(field.value for field in PlantField)


# ------------------------------------------------------------- the Plants page


@allowed_for(Permission.VIEW_PLANTS)
@never_cache
@require_safe
def plants(request: HttpRequest) -> HttpResponse:
    """`/plants/`: the list, or the search with `?q=` (AC1–AC4), narrowed by
    `?status=` (I-2)."""
    typed = request.GET.get("q", "")[:MOST_SEARCH_SHOWN]
    asked = request.GET.get("status")
    status = next((s for s in LISTED_STATUSES if s == asked), None)
    # Typing (htmx) lists an ID's plant; Enter or the button opens it (I-4).
    results = search_plants(typed, status, may_open=not is_htmx(request))
    if results.opens is not None:
        if results.former_sku:
            now = pages.label_of(results.opens)
            messages.info(
                request,
                _("%(old)s is now %(now)s") % {"old": results.former_sku, "now": now},
            )
        return redirect(pages.plant_url(results.opens.pk))
    may_register = may_add_plants(signed_in_user(request))
    empty = pages.nothing_found(typed, results.genus_code, may_register, status)
    page = Paginator(results.hits, PAGE_SIZE).get_page(request.GET.get("page"))
    shown = list(page.object_list)
    available = sellable_detail(
        signed_in_user(request), [hit.plant.pk for hit in shown]
    )
    table = pages.plants_table(shown, empty, available)
    context = {
        "q": typed,
        "status": status,
        "filters": pages.status_filters(typed, status),
        "query": pages.list_query(typed, status),
        "table": table,
        "page": page,
        "may_register": may_register,
        "register_url": reverse("plant_new"),
    }
    return render(request, "plants/list.html", context)


# ------------------------------------------------------------------ Register


def checked_token(genus: str, name: str) -> str:
    """What the duplicates step was shown for: the genus code and the name text."""
    return f"{genus}|{tidy_text(name)}"


def new_plant_from(form: RegisterForm, request: HttpRequest) -> NewPlant:
    data = form.cleaned_data
    return NewPlant(
        genus_code=data["genus"],
        full_name=data["full_name"],
        held=data["held"] == "yes",
        source=data["source"] or None,
        source_note=data["source_note"],
        notes=data["notes"],
        keep_genus_word=request.POST.get("keep_genus_word") == "on",
    )


def register_context(request: HttpRequest, form: RegisterForm) -> dict[str, Any]:
    can_keep = may(
        standing(signed_in_user(request)).role, Permission.CORRECT_PLANT_NAME
    )
    return {"form": form, "action": request.path, "can_keep": can_keep}


def duplicates_step(request: HttpRequest, form: RegisterForm) -> HttpResponse | None:
    """The "Check these first" answer, or None when the person has seen the list."""
    genus, name = form.cleaned_data["genus"], form.cleaned_data["full_name"]
    token = checked_token(genus, name)
    if not genus or not name.strip() or form.cleaned_data["checked"] == token:
        return None
    if saved_a_moment_ago(signed_in_user(request), genus, name):
        return None
    similar = likely_duplicates(genus, tidy_text(name))
    if not similar:
        return None
    data = request.POST.copy()
    data["checked"] = token
    shown = RegisterForm(data)
    shown.is_valid()
    context = register_context(request, shown)
    context["duplicates"] = [(pages.label_of(p), p) for p in similar]
    return answer_refused(request, NEW_PAGE, NEW_FORM, context)


@allowed_for(Permission.LOG_WORK)
@never_cache
@require_http_methods(["GET", "POST"])
def plant_new(request: HttpRequest) -> HttpResponse:
    """`/plants/new/`: Register a plant, with the likely duplicates first (AC5–AC12)."""
    user = signed_in_user(request)
    if request.method != "POST":
        initial = {
            "full_name": request.GET.get("name", ""),
            "genus": request.GET.get("genus", ""),
        }
        return render(
            request, NEW_PAGE, register_context(request, RegisterForm(initial=initial))
        )
    form = RegisterForm(request.POST)
    context = register_context(request, form)
    if form.is_valid():
        if (checking := duplicates_step(request, form)) is not None:
            return checking
        try:
            plant, created = register_plant(user, new_plant_from(form, request))
        except GenusWordRefused as refusal:
            refused_on(form, refusal)
            context["fix"] = refusal.fixed
        except NameTaken as refusal:
            refused_on(form, refusal)
            context["taken"] = (pages.label_of(refusal.plant), refusal.plant)
        except Refused as refusal:
            refused_on(form, refusal)
        else:
            words = (
                _("%(id)s registered.")
                if created
                else _("%(id)s was already registered.")
            )
            messages.success(request, words % {"id": plant_id(plant.pk)})
            return redirect_to(request, pages.plant_url(plant.pk))
    return answer_refused(request, NEW_PAGE, NEW_FORM, context)


# ----------------------------------------------------------------- the plant


def lines_of(user: User, found: Plant) -> Table | None:
    """The plant's "Lines" table, or None when it has none (U2.1 F12)."""
    rows = plant_lines(user, found.pk)
    if not rows:
        return None
    tops = Batch.objects.filter(pk__in=[row.top_id for row in rows])
    return lines_table(rows, {top.pk: top for top in tops.select_related("plant")})


@allowed_for(Permission.VIEW_PLANTS)
@never_cache
@require_safe
def plant(request: HttpRequest, plant_id: int) -> HttpResponse:
    """`/plants/<id>/`: any plant, Voided and Retired too (AC13)."""
    found = get_object_or_404(
        Plant.objects.select_related("genus", "created_by"), pk=plant_id
    )
    user = signed_in_user(request)
    show_zoho = may(standing(user).role, Permission.SEE_ZOHO_REFS)
    is_open_only = request.GET.get("batches") != "all"
    availability = sellable_detail(user, [found.pk])[found.pk]
    context = {
        "reservations": plant_section(user, found, availability),
        "detail": pages.plant_detail(found, show_zoho),
        "can_correct": bool(fields_open_to(user, found)),
        "edit_url": pages.plant_url(found.pk, "edit"),
        "buttons": pages.move_buttons(found, moves_for(user, found)),
        "history": pages.status_history(found),
        "availability": availability_section(found, availability),
        "lines": lines_of(user, found),
        "batches": plant_batches(found, open_only=is_open_only),
        "is_open_only": is_open_only,
        "start_url": reverse("batch_start", args=[found.pk]),
        "can_start": may(standing(user).role, Permission.LOG_WORK)
        and found.status in BATCH_STATUSES,
    }
    return render(request, "plants/plant.html", context)


# ---------------------------------------------------------------- the moves


def move_context(
    request: HttpRequest, found: Plant, move: Move, form: MoveForm, is_stuck: bool
) -> dict[str, Any]:
    """`is_stuck`: the refusal isn't about a field, so only Cancel is left."""
    return {
        "form": form,
        "action": request.path,
        "plant_url": pages.plant_url(found.pk),
        "label": pages.label_of(found),
        "page": pages.move_page(found, move),
        "is_stuck": is_stuck,
    }


def change_posted(form: MoveForm, move: Move) -> StatusChange:
    data = form.cleaned_data
    return StatusChange(
        move=move,
        from_status=PlantStatus(data["from_status"]),
        note=data.get("note", ""),
        reason_code=data.get("reason_code", ""),
        previewed_sku=data.get("previewed_sku", ""),
    )


@allowed_for(Permission.PROMOTE_PLANT)  # the widest move row
@never_cache
@require_http_methods(["GET", "POST"])
def plant_move(request: HttpRequest, plant_id: int, move: Move) -> HttpResponse:
    """`/plants/<id>/<move>/`: the confirm page and the move (U1.2 §5.2)."""
    require(request.user, permission_for(move))  # before the 404 and the form
    found = get_object_or_404(Plant.objects.select_related("genus"), pk=plant_id)
    if request.method != "POST":
        try:
            check_open(found, move)
        except Refused as refusal:  # a stale link: say why on the plant page
            messages.error(request, refusal.message)
            return redirect(pages.plant_url(found.pk))
        initial = {"from_status": found.status, "previewed_sku": preview_sku(found)}
        form = MoveForm(move, initial=initial)
        return render(
            request, MOVE_PAGE, move_context(request, found, move, form, False)
        )
    form = MoveForm(move, request.POST)
    is_stuck = False
    if form.is_valid():
        change = change_posted(form, move)
        try:
            outcome = change_status(signed_in_user(request), found.pk, change)
        except Refused as refusal:
            is_stuck = not refused_on(form, refusal)
        else:
            messages.success(request, pages.done_message(outcome, change))
            return redirect_to(request, pages.plant_url(found.pk))
    context = move_context(request, found, move, form, is_stuck)
    return answer_refused(request, MOVE_PAGE, MOVE_FORM, context)


# ------------------------------------------------------------------- Correct


def changes_posted(request: HttpRequest) -> PlantChanges:
    """Only the fields the form posted; a field not posted is left alone."""
    posted = {name: request.POST.get(name) for name in FIELD_NAMES}
    return PlantChanges(**posted, keep_genus_word=False)


def edit_context(
    request: HttpRequest, found: Plant, form: CorrectForm
) -> dict[str, Any]:
    return {
        "form": form,
        "action": request.path,
        "plant": found,
        "plant_url": pages.plant_url(found.pk),
        "title": f"{found.genus.name} {found.full_name}",
    }


@allowed_for(Permission.VIEW_PLANTS)
@never_cache
@require_http_methods(["GET", "POST"])
def plant_edit(request: HttpRequest, plant_id: int) -> HttpResponse:
    """`/plants/<id>/edit/`: Correct; the form shows only the open fields (AC14)."""
    found = get_object_or_404(Plant.objects.select_related("genus"), pk=plant_id)
    user = signed_in_user(request)
    opened = fields_open_to(user, found)
    if request.method != "POST":
        if not opened:
            return HttpResponseRedirect(pages.plant_url(found.pk))
        return render(
            request, EDIT_PAGE, edit_context(request, found, CorrectForm(opened, found))
        )
    refusal = None
    try:
        correct_plant(user, found.pk, changes_posted(request))
    except Refused as caught:
        refusal = caught
    else:
        messages.success(request, _("Saved."))
        return redirect_to(request, pages.plant_url(found.pk))
    # Drawn again with what is still open now (the 10 minutes may have run out).
    opened = fields_open_to(user, found)
    if not opened:
        messages.error(request, refusal.message)
        return redirect_to(request, pages.plant_url(found.pk))
    form = CorrectForm(opened, found, request.POST)
    form.is_valid()
    refused_on(form, refusal)
    return answer_refused(
        request, EDIT_PAGE, EDIT_FORM, edit_context(request, found, form)
    )
