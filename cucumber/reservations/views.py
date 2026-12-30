"""The reservation pages (U5.7 design §4). Thin: read the form, call a service."""

from typing import Any
from urllib.parse import urlencode

from django.contrib import messages
from django.core.paginator import Paginator
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_safe

from cucumber.accounts.permissions import Permission, allowed_for
from cucumber.accounts.views import signed_in_user
from cucumber.batches.availability import open_reservations
from cucumber.core.answers import answer_refused, refused_on
from cucumber.core.refusals import Refused, said
from cucumber.core.requests import is_htmx, redirect_to
from cucumber.plants.models import Plant
from cucumber.plants.pages import label_of
from cucumber.references.lists import ListName
from cucumber.references.reading import all_items
from cucumber.reservations import pages
from cucumber.reservations.forms import ReleaseForm, ReserveForm
from cucumber.reservations.ledger import is_on
from cucumber.reservations.models import Reservation
from cucumber.reservations.services import (
    check_open_plant,
    check_release,
    check_reserve,
    order_of,
    release,
    reserve,
)

PAGE_SIZE = 50
FORM = "batches/_start_form.html"
FORM_PAGE = "reservations/form.html"


def check_on() -> None:
    if not is_on():
        raise Http404


@allowed_for(Permission.VIEW_PLANTS)
@never_cache
@require_safe
def index(request: HttpRequest) -> HttpResponse:
    """`/reservations/`: every open order, short ones first (AC13)."""
    check_on()
    user = signed_in_user(request)
    everything = open_reservations(user)
    held = Plant.objects.filter(pk__in={each.order.plant_id for each in everything})
    labels = {plant.pk: label_of(plant) for plant in held}
    channels = {
        code: item.label for code, item in all_items(ListName.SALE_CHANNELS).items()
    }
    asked = request.GET.get("plant", "")
    plant = int(asked) if asked.isdecimal() and int(asked) in labels else None
    channel = request.GET.get("channel")
    channel = channel if channel in channels else None
    found = [
        each
        for each in everything
        if plant in (None, each.order.plant_id)
        and channel in (None, each.order.channel)
    ]
    page = Paginator(found, PAGE_SIZE).get_page(request.GET.get("page"))
    picked = {"plant": plant, "channel": channel}
    context = {
        "lines": pages.lines(
            page.object_list, labels, can_release=pages.may_reserve(user)
        ),
        "page": page,
        "query": urlencode({key: value for key, value in picked.items() if value}),
        "plants": sorted(labels.items(), key=lambda item: item[1]),
        "channels": channels.items(),
        "plant": plant,
        "channel": channel,
    }
    return render(request, "reservations/list.html", context)


def answer(request: HttpRequest, context: dict[str, Any]) -> HttpResponse:
    return render(request, FORM if is_htmx(request) else FORM_PAGE, context)


def channel_words(channel: str, order_id: str) -> str:
    return pages.order_words(all_items(ListName.SALE_CHANNELS)[channel].label, order_id)


@allowed_for(Permission.RESERVE)
@never_cache
@require_http_methods(["GET", "POST"])
def plant_reserve(request: HttpRequest, plant_id: int) -> HttpResponse:
    """`/plants/<id>/reserve/`: promise plants to an order."""
    check_on()
    plant = get_object_or_404(Plant, pk=plant_id)
    name, back = label_of(plant), reverse("plant", args=[plant.pk])
    context: dict[str, Any] = {
        "title": _("Reserve %(plant)s") % {"plant": name},
        "action": request.path,
        "back_url": back,
        "back_name": name,
    }
    if request.method != "POST":
        try:
            check_open_plant(plant.pk)
        except Refused as refusal:
            return render(request, FORM_PAGE, {**context, "stuck": refusal.message})
        form = ReserveForm(initial=ReserveForm.fresh(step="check"))
        return render(request, FORM_PAGE, {**context, "form": form})
    form = ReserveForm(request.POST)
    context["form"] = form
    if form.is_valid():
        data = form.cleaned_data
        asked = (plant.pk, data["qty"], data["sale_channel"], data["order_id"])
        try:
            if data["step"] == "change":
                return answer(request, context)
            if data["step"] != "save":
                found = check_reserve(*asked)
                order = channel_words(data["sale_channel"], found.order_id)
                context["summary"] = pages.reserve_summary(name, data["qty"], order)
                context["warning"] = pages.short_warning(found.free, found.short)
                return answer(request, context)
            reserve(data["operation_id"], signed_in_user(request), *asked)
        except Refused as refusal:
            refused_on(form, refusal)
        else:
            words = pages.reserved_text(name, data["qty"], data["order_id"].strip())
            messages.success(request, words)
            return redirect_to(request, back)
    return answer_refused(request, FORM_PAGE, FORM, context)


@allowed_for(Permission.RESERVE)
@never_cache
@require_http_methods(["GET", "POST"])
def reservation_release(request: HttpRequest, reservation_id: int) -> HttpResponse:
    """`/reservations/<id>/release/`: give an order's plants back."""
    check_on()
    row = get_object_or_404(Reservation, pk=reservation_id)
    back = reverse("reservations")
    context: dict[str, Any] = {
        "title": _("Release order %(order)s") % {"order": row.order_id},
        "action": request.path,
        "back_url": back,
        "back_name": _("Reservations"),
    }
    if request.method != "POST":
        order = order_of(row.pk)[1]
        if order is None:
            stuck = said("release_more_than_open", n=0).message
            return render(request, FORM_PAGE, {**context, "stuck": stuck})
        initial = ReleaseForm.fresh(step="check", qty=order.quantity)
        form = ReleaseForm(initial=initial)
        return render(request, FORM_PAGE, {**context, "form": form})
    form = ReleaseForm(request.POST)
    context["form"] = form
    if form.is_valid():
        data = form.cleaned_data
        try:
            if data["step"] == "change":
                return answer(request, context)
            if data["step"] != "save":
                found = check_release(row.pk, data["qty"], data["reason"])
                order_name = channel_words(row.sale_channel_id, row.order_id)
                context["summary"] = pages.release_summary(
                    data["qty"], order_name, found.left
                )
                return answer(request, context)
            release(
                data["operation_id"],
                signed_in_user(request),
                row.pk,
                data["qty"],
                data["reason"],
            )
        except Refused as refusal:
            refused_on(form, refusal)
        else:
            messages.success(request, pages.released_text(data["qty"], row.order_id))
            return redirect_to(request, back)
    return answer_refused(request, FORM_PAGE, FORM, context)
