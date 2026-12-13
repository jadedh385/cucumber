"""The Dashboard and the open batches behind a chart 1 bar (U5.3 design §5).
`metrics_views.metrics` hands the Dashboard here. Never cached.
"""

from urllib.parse import urlencode

from django.core.paginator import Paginator
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from cucumber.accounts.permissions import Permission, allowed_for, may, standing
from cucumber.accounts.views import signed_in_user
from cucumber.batches.dashboard import board, now_behind
from cucumber.batches.dashboard_pages import Asked, charts, stage_name, unit_heading
from cucumber.batches.metrics import Period, Scope, mine_of
from cucumber.batches.metrics_pages import (
    PAGE_SIZE,
    DashboardForm,
    asked_plant,
    asks_for_me,
    picked_dates,
    plant_choices,
    table_links,
    twelve_weeks,
)
from cucumber.batches.pages import plants_words
from cucumber.core.kit import Column, Empty, Row, Table, item_text
from cucumber.ids.formats import batch_short_name
from cucumber.references.fixed import CountUnit
from cucumber.references.lists import ListName
from cucumber.references.reading import all_items

ALL_DATES = {"from": "", "to": ""}


def dashboard_page(request: HttpRequest) -> HttpResponse:
    """`/metrics/?from=&to=&plant=&me=`."""
    user = signed_in_user(request)
    is_mine = asks_for_me(request)
    if is_mine:
        mine_of(user)  # refused even when a bad filter means nothing is read
    picked = picked_dates(request)
    if picked == twelve_weeks():  # sent back by the form, not chosen
        picked = {}
    dates = picked or twelve_weeks()
    plants = plant_choices()
    may_ask = may(standing(user).role, Permission.VIEW_OWN_STAFF_CONTAMINATION)
    form = DashboardForm(
        {**dates, "plant": request.GET.get("plant", ""), "me": request.GET.get("me")},
        plants,
        may_ask,
    )
    period = form.period()
    drawn = None
    if period is not None:
        plant = form.cleaned_data["plant"]
        scope = Scope(int(plant) if plant else None, is_mine)
        found = board(user, period, scope, None if picked else Period(None, None))
        asked = Asked(dates, picked or ALL_DATES, plant, is_mine)
        drawn = charts(found, plants, asked)
    return render(
        request,
        "batches/dashboard.html",
        {"form": form, "charts": drawn, "tables": table_links(user, None, picked)},
    )


@allowed_for(Permission.VIEW_DASHBOARDS)
@never_cache
@require_safe
def metrics_now(request: HttpRequest) -> HttpResponse:
    """`/metrics/now/?stage=&unit=&quarantined=&plant=&page=`: the open batches
    behind one chart 1 bar."""
    stage, unit = request.GET.get("stage", ""), request.GET.get("unit", "")
    held = request.GET.get("quarantined", "")
    # PostgreSQL refuses a NUL byte with an error, not an empty result.
    if held not in ("0", "1") or unit not in CountUnit.values or "\x00" in stage:
        raise Http404
    plant = asked_plant(request)
    found = now_behind(
        signed_in_user(request),
        plant[0] if plant else None,
        stage,
        unit,
        held == "1",
    )
    page = Paginator(found, PAGE_SIZE).get_page(request.GET.get("page"))
    locations = all_items(ListName.LOCATIONS)
    rows = tuple(
        Row(
            (
                batch_short_name(each.plant.sku_id, each.plant_id, each.plant_seq),
                each.plant.full_name,
                item_text(ListName.LOCATIONS, locations, each.location_id),
                plants_words(each),
            ),
            reverse("batch", args=[each.pk]),
        )
        for each in page
    )
    table = Table(
        (
            Column(_("Batch"), is_main=True),
            Column(_("Plant")),
            Column(_("Location")),
            Column(_("Units")),
        ),
        rows,
        Empty(_("No open batches.")),
    )
    title = " · ".join(
        [stage_name()(stage)]
        + ([_("Quarantined")] if held == "1" else [])
        + ([plant[1]] if plant else [])
    )
    query = {"stage": stage, "unit": unit, "quarantined": held}
    if plant:
        query["plant"] = str(plant[0])
    return render(
        request,
        "batches/metrics_now.html",
        {
            "title": title,
            "unit": unit_heading(CountUnit(unit)),
            "table": table,
            "page": page,
            "query": urlencode(query),
            "back_href": f"{reverse('metrics')}?"
            + urlencode({"plant": query.get("plant", "")}),
        },
    )
