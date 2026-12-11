"""The Metrics page and the batches behind each line (U5.1a design §5, §6).
They pick and word what `metrics` found. Never cached.
"""

from collections.abc import Iterable
from urllib.parse import urlencode

from django.contrib.auth.models import User
from django.core.paginator import Paginator
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from cucumber.accounts.permissions import Permission, allowed_for
from cucumber.accounts.views import signed_in_user
from cucumber.batches import dashboard_views, growth_views
from cucumber.batches.growth import Growth
from cucumber.batches.media_results import MIN_BATCHES, behind_words, rate_words
from cucumber.batches.metrics import (
    By,
    Cell,
    MetricBatch,
    Scope,
    behind,
    cells,
    metric_batches,
    mine_of,
    staff_seen,
)
from cucumber.batches.metrics_pages import (
    PAGE_SIZE,
    TABLE_NAMES,
    PeriodForm,
    asked_plant,
    asks_for_me,
    chosen_dates,
    kept_filters,
    list_back_href,
    opening_dates,
    picked_dates,
    table_links,
)
from cucumber.core.dates import day_words, iso_week, week_words
from cucumber.core.kit import Column, Empty, Row, Table, item_text
from cucumber.references.fixed import CountUnit
from cucumber.references.lists import ListName
from cucumber.references.reading import all_items


def chosen_table(request: HttpRequest) -> By | Growth:
    name = request.GET.get("by", By.PLANT)
    try:
        return Growth(name) if name in Growth else By(name)
    except ValueError:
        raise Http404 from None


def line_names(by: By, found: Iterable[MetricBatch]) -> dict[str, str]:
    """What each line is called, by key. One query at most."""
    match by:
        case By.PLANT:
            return {str(each.plant_pk): each.plant_label for each in found}
        case By.MEDIUM:
            media = all_items(ListName.MEDIA_CODES)
            return {
                each.media_code: item_text(ListName.MEDIA_CODES, media, each.media_code)
                for each in found
            }
        case By.STAFF:
            people = User.objects.filter(pk__in={each.staff_id for each in found})
            return {str(each.pk): each.first_name or each.email for each in people}
        case By.WEEK | By.OUTPUT:
            days = (each.counted.entered_on for each in found)
            return {iso_week(day): week_words(day) for day in days}


def line_value(by: By, line: Cell) -> str:
    if by is By.OUTPUT:
        return _("%(made)d made") % {"made": line.made}
    return rate_words(line.percent, line.contaminated, line.put_on, line.batches)


def metrics_table(
    by: By, found: tuple[MetricBatch, ...], dates: dict[str, str]
) -> Table:
    names = line_names(by, found)
    lines = cells(found, by)
    if by is By.STAFF:  # A-Z by name, never by figure (F9)
        lines = tuple(
            sorted(lines, key=lambda line: (names[line.key].casefold(), line.key))
        )
    week = by in (By.WEEK, By.OUTPUT)
    first = _("Week") if week else str(TABLE_NAMES[by])
    value = _("Output") if by is By.OUTPUT else _("Contamination")
    rows = tuple(
        Row(
            (
                names.get(line.key, line.key),
                str(CountUnit(line.count_unit).label),
                behind_words(line.batches, line.still_open),
                line_value(by, line),
            ),
            batches_href(by, line, dates),
        )
        for line in lines
    )
    return Table(
        (
            Column(first, is_main=True),
            Column(_("Unit")),
            Column(_("Batches")),
            Column(value),
        ),
        rows,
        Empty(
            _("Nothing was made by subculture between these dates.")
            if by is By.OUTPUT
            else _("No batches put on between these dates.")
        ),
    )


def batches_href(by: By, line: Cell, dates: dict[str, str]) -> str:
    query = {"by": by.value, "key": line.key, "unit": line.count_unit, **dates}
    return f"{reverse('metrics_batches')}?{urlencode(query)}"


@allowed_for(Permission.VIEW_DASHBOARDS)
@never_cache
@require_safe
def metrics(request: HttpRequest) -> HttpResponse:
    """`/metrics/?by=&from=&to=`: the Dashboard, or with `by` one table. With
    neither date, the last 12 weeks, but for the tables that open on all dates
    (U5.1b F15)."""
    if request.GET.get("by", "dashboard") == "dashboard":
        return dashboard_views.dashboard_page(request)
    user = signed_in_user(request)
    by = chosen_table(request)
    if isinstance(by, Growth):
        return growth_views.table_page(request, by)
    if by is By.STAFF:
        staff_seen(user)  # refused even when a bad date means nothing is read
    picked = picked_dates(request)
    dates = picked or opening_dates(by)
    form = PeriodForm(dates)
    period = form.period()
    table = None
    if period is not None:
        table = metrics_table(by, metric_batches(user, by, period), dates)
    return render(
        request,
        "batches/metrics.html",
        {
            "by": by.value,
            "form": form,
            "table": table,
            "min_batches": MIN_BATCHES,
            "tables": table_links(user, by, picked),
        },
    )


@allowed_for(Permission.VIEW_DASHBOARDS)
@never_cache
@require_safe
def metrics_batches(request: HttpRequest) -> HttpResponse:
    """`/metrics/batches/?by=&key=&unit=&from=&to=&plant=&me=&back=&page=`: the
    batches behind one line (AC7). The links carry both dates; a missing one is
    no limit."""
    by = chosen_table(request)
    user = signed_in_user(request)
    is_mine = asks_for_me(request)
    if is_mine:
        if isinstance(by, Growth):
            raise Http404  # growth figures have no "mine" (U5.3 §6)
        mine_of(user)
    plant = asked_plant(request)
    dates = chosen_dates(request)
    period = PeriodForm(dates).period()
    if period is None:
        raise Http404
    if isinstance(by, Growth):
        return growth_views.list_page(request, by, period, plant)
    key, unit = request.GET.get("key", ""), request.GET.get("unit", "")
    scope = Scope(plant[0] if plant else None, is_mine)
    found = behind(user, by, period, key, unit, scope)
    [total] = cells(found, by)  # over every page
    page = Paginator(found, PAGE_SIZE).get_page(request.GET.get("page"))
    query = {"by": by.value, "key": key, "unit": unit, **dates, **kept_filters(request)}
    title = [line_names(by, found).get(key, key)]
    if plant and by is not By.PLANT:
        title.append(plant[1])
    if is_mine:
        title.append(_("You"))
    return render(
        request,
        "batches/metrics_batches.html",
        {
            "title": " · ".join(title),
            "unit": CountUnit(unit).label,
            "output": by is By.OUTPUT,
            "value": line_value(by, total),
            "behind": behind_words(total.batches, total.still_open),
            "total": total,
            "page": page,
            "batches": tuple(
                (
                    each,
                    day_words(each.counted.entered_on),
                    reverse("batch", args=[each.counted.batch_id]),
                )
                for each in page
            ),
            "query": urlencode(query),
            "back_href": list_back_href(request, by, dates),
        },
    )
