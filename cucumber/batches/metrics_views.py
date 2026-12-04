"""The Metrics page and the batches behind each line (U5.1a design §5, §6).
They pick and word what `metrics` found. Never cached.
"""

from collections.abc import Iterable, Mapping
from datetime import date
from typing import Any
from urllib.parse import urlencode

from django import forms
from django.contrib.auth.models import User
from django.core.paginator import Paginator
from django.core.validators import MaxValueValidator, MinValueValidator
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from cucumber.accounts.permissions import Permission, allowed_for
from cucumber.accounts.views import signed_in_user
from cucumber.batches.media_results import MIN_BATCHES, behind_words, rate_words
from cucumber.batches.metrics import (
    By,
    Cell,
    MetricBatch,
    Period,
    behind,
    cells,
    last_weeks,
    may_see_staff,
    metric_batches,
    staff_seen,
)
from cucumber.core.dates import day_words
from cucumber.core.kit import Column, Empty, Row, Table, item_text
from cucumber.references.fixed import CountUnit
from cucumber.references.lists import ListName
from cucumber.references.reading import all_items

PAGE_SIZE = 50
# Outside these the date sums overflow; no batch is dated there.
EARLIEST, LATEST = date(2000, 1, 1), date(2100, 12, 31)
BAD_DATE = gettext_lazy("Enter the date as day, month and year.")
TABLE_NAMES = {
    By.PLANT: gettext_lazy("Plant"),
    By.MEDIUM: gettext_lazy("Medium"),
    By.WEEK: gettext_lazy("Week"),
    By.STAFF: gettext_lazy("Staff"),
    By.OUTPUT: gettext_lazy("Output"),
}


def day_field(label: str) -> forms.DateField:
    return forms.DateField(
        label=label,
        required=False,
        widget=forms.DateInput(
            attrs={"type": "date", "class": "input"}, format="%Y-%m-%d"
        ),
        error_messages={"invalid": BAD_DATE},
        validators=[
            MinValueValidator(EARLIEST, BAD_DATE),
            MaxValueValidator(LATEST, BAD_DATE),
        ],
    )


class PeriodForm(forms.Form):
    """`?from=&to=` ("from" is a Python word, so the fields are added here)."""

    def __init__(self, data: Mapping[str, str]) -> None:
        super().__init__(data)
        self.fields["from"] = day_field(_("Put on from"))
        self.fields["to"] = day_field(_("to"))

    def clean(self) -> dict[str, Any]:
        found = super().clean() or {}
        first, last = found.get("from"), found.get("to")
        if first and last and first > last:
            raise forms.ValidationError(_("The first date is after the last date."))
        return found

    def period(self) -> Period | None:
        """None when a date is wrong."""
        if not self.is_valid():
            return None
        return Period(self.cleaned_data["from"], self.cleaned_data["to"])


def chosen_table(request: HttpRequest) -> By:
    try:
        return By(request.GET.get("by", By.PLANT))
    except ValueError:
        raise Http404 from None


def chosen_dates(request: HttpRequest) -> dict[str, str]:
    """`from` and `to` as asked."""
    return {name: request.GET.get(name, "") for name in ("from", "to")}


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
            return {}  # the key is the week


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


def table_href(by: By, dates: dict[str, str]) -> str:
    return f"{reverse('metrics')}?{urlencode({'by': by.value, **dates})}"


def batches_href(by: By, line: Cell, dates: dict[str, str]) -> str:
    query = {"by": by.value, "key": line.key, "unit": line.count_unit, **dates}
    return f"{reverse('metrics_batches')}?{urlencode(query)}"


@allowed_for(Permission.VIEW_DASHBOARDS)
@never_cache
@require_safe
def metrics(request: HttpRequest) -> HttpResponse:
    """`/metrics/?by=&from=&to=`: one table. With neither date, the last 12
    weeks."""
    user = signed_in_user(request)
    by = chosen_table(request)
    if by is By.STAFF:
        staff_seen(user)  # refused even when a bad date means nothing is read
    if "from" in request.GET or "to" in request.GET:
        dates = chosen_dates(request)
    else:
        opened = last_weeks()
        dates = {"from": str(opened.first), "to": str(opened.last)}
    form = PeriodForm(dates)
    period = form.period()
    table = None
    if period is not None:
        table = metrics_table(by, metric_batches(user, by, period), dates)
    staff = may_see_staff(user)
    return render(
        request,
        "batches/metrics.html",
        {
            "by": by.value,
            "form": form,
            "table": table,
            "min_batches": MIN_BATCHES,
            "tables": tuple(
                (name, table_href(each, dates), each is by)
                for each, name in TABLE_NAMES.items()
                if each is not By.STAFF or staff
            ),
        },
    )


@allowed_for(Permission.VIEW_DASHBOARDS)
@never_cache
@require_safe
def metrics_batches(request: HttpRequest) -> HttpResponse:
    """`/metrics/batches/?by=&key=&unit=&from=&to=&page=`: the batches behind
    one line (AC7). The links carry both dates; a missing one is no limit."""
    by = chosen_table(request)
    dates = chosen_dates(request)
    period = PeriodForm(dates).period()
    if period is None:
        raise Http404
    key, unit = request.GET.get("key", ""), request.GET.get("unit", "")
    found = behind(signed_in_user(request), by, period, key, unit)
    [total] = cells(found, by)  # over every page
    page = Paginator(found, PAGE_SIZE).get_page(request.GET.get("page"))
    query = {"by": by.value, "key": key, "unit": unit, **dates}
    return render(
        request,
        "batches/metrics_batches.html",
        {
            "title": line_names(by, found).get(key, key),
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
            "back_href": table_href(by, dates),
        },
    )
