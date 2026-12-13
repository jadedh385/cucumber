"""The Multiplication, Stages and Weeks-to-saleable tables and what is behind
each line (U5.1b design §5, §6). They pick and word what `growth` found;
`metrics_views` hands these three here.
"""

from collections.abc import Callable, Sequence
from datetime import date
from typing import Any, assert_never
from urllib.parse import urlencode

from django.core.paginator import Paginator
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy, ngettext

from cucumber.accounts.views import signed_in_user
from cucumber.batches.growth import (
    READS,
    Counted,
    FactorCell,
    Growth,
    LineCounted,
    LineEnd,
    SaleableCell,
    SessionCounted,
    StageCell,
    Stay,
    StayEnd,
    behind,
    factor_cells,
    saleable_cells,
    stage_cells,
    weeks,
)
from cucumber.batches.media_results import MIN_BATCHES
from cucumber.batches.metrics import Period
from cucumber.batches.metrics_pages import (
    PAGE_SIZE,
    PeriodForm,
    chosen_dates,
    kept_filters,
    list_back_href,
    opening_dates,
    picked_dates,
    table_links,
)
from cucumber.core.dates import day_words
from cucumber.core.kit import Column, Empty, Row, Table, item_text
from cucumber.core.templatetags.kit import about
from cucumber.references.fixed import CountUnit
from cucumber.references.lists import ListName
from cucumber.references.reading import all_items

FIRST_LABEL = {
    Growth.FACTOR: gettext_lazy("Subcultured from"),
    Growth.STAGE: gettext_lazy("Entered the stage from"),
    Growth.SALEABLE: gettext_lazy("Line started from"),
}
EMPTY = {
    Growth.FACTOR: gettext_lazy("No subcultures between these dates."),
    Growth.STAGE: gettext_lazy("No batches entered a stage between these dates."),
    Growth.SALEABLE: gettext_lazy("No lines started between these dates."),
}


def too_few(what: str, number: int) -> str:
    return _("Not enough %(what)s yet (%(n)d of %(least)d)") % {
        "what": what,
        "n": number,
        "least": MIN_BATCHES,
    }


def factor_words(cell: FactorCell) -> str:
    if cell.factor is None:
        return too_few(_("sessions"), cell.sessions)
    if cell.cycle_days is None:
        cycle = too_few(_("sessions with a cycle"), cell.with_cycle)
    else:
        cycle = _("typical cycle %(days)s days") % {"days": cell.cycle_days}
        if cell.with_cycle < cell.sessions:
            cycle += " · " + _("cycle from %(n)d of %(all)d") % {
                "n": cell.with_cycle,
                "all": cell.sessions,
            }
    return f"{about(cell.factor, cell.is_estimate)} · {cycle}"


def entered_words(cell: StageCell) -> str:
    batches = ngettext("%(n)d batch", "%(n)d batches", cell.entered)
    return _("%(batches)s, %(running)d still running, %(ended)d ended") % {
        "batches": batches % {"n": cell.entered},
        "running": cell.running,
        "ended": cell.ended,
    }


def moved_words(cell: StageCell) -> str:
    if cell.percent is None:
        share = too_few(_("batches"), cell.entered)
    else:
        share = _("%(percent)s %% (%(moved)d of %(entered)d)") % {
            "percent": cell.percent,
            "moved": cell.moved_on,
            "entered": cell.entered,
        }
    return f"{share} · " + _("%(n)d still open") % {"n": cell.still_open}


def days_words(cell: StageCell) -> str:
    if cell.median_days is None:
        return too_few(_("stays"), cell.finished)
    return _("%(days)s days (%(n)d stays)") % {
        "days": cell.median_days,
        "n": cell.finished,
    }


def line_words(cell: SaleableCell) -> str:
    count = ngettext("%(n)d line", "%(n)d lines", cell.lines)
    return _("%(lines)s, %(not_yet)d not there yet, %(ended)d ended") % {
        "lines": count % {"n": cell.lines},
        "not_yet": cell.not_yet,
        "ended": cell.ended,
    }


def weeks_words(cell: SaleableCell) -> str:
    if cell.median_weeks is None:
        return too_few(_("lines"), cell.arrived)
    return _("%(weeks)s weeks") % {"weeks": cell.median_weeks}


def line_title(found: Counted) -> str:
    """What a line is called."""
    if isinstance(found, Stay):
        return item_text(ListName.STAGES, all_items(ListName.STAGES), found.stage)
    return found.plant_label


def stage_rows(found: Sequence[Stay], href: Callable[[str], str]) -> tuple[Row, ...]:
    names = all_items(ListName.STAGES)
    return tuple(
        Row(
            (
                item_text(ListName.STAGES, names, cell.key),
                entered_words(cell),
                moved_words(cell),
                days_words(cell),
            ),
            href(cell.key),
        )
        for cell in stage_cells(found)
    )


def growth_table(by: Growth, found: Sequence[Any], dates: dict[str, str]) -> Table:
    def href(key: str, unit: str = "") -> str:
        query = {"by": by.value, "key": key, "unit": unit, **dates}
        return f"{reverse('metrics_batches')}?{urlencode(query)}"

    first = {
        str(each.plant_pk): each.plant_label
        for each in found
        if not isinstance(each, Stay)
    }
    heads: tuple[str, ...]
    match by:
        case Growth.FACTOR:
            heads = (_("Plant"), _("Unit"), _("Sessions"), _("Factor and cycle"))
            rows = tuple(
                Row(
                    (
                        first[cell.key],
                        str(CountUnit(cell.count_unit).label),
                        str(cell.sessions),
                        factor_words(cell),
                    ),
                    href(cell.key, cell.count_unit),
                )
                for cell in factor_cells(found)
            )
        case Growth.STAGE:
            heads = (_("Stage"), _("Batches"), _("Moved on"), _("Median days"))
            rows = stage_rows(found, href)
        case Growth.SALEABLE:
            heads = (_("Plant"), _("Lines"), _("Median weeks"))
            rows = tuple(
                Row((first[c.key], line_words(c), weeks_words(c)), href(c.key))
                for c in saleable_cells(found)
            )
        case _:
            assert_never(by)
    columns = (Column(heads[0], is_main=True), *map(Column, heads[1:]))
    return Table(columns, rows, Empty(str(EMPTY[by])))


def table_page(request: HttpRequest, by: Growth) -> HttpResponse:
    picked = picked_dates(request)
    dates = picked or opening_dates(by)  # F6, F15
    form = PeriodForm(dates, str(FIRST_LABEL[by]))
    period = form.period()
    table = None
    if period is not None:
        found = READS[by](signed_in_user(request), period)
        table = growth_table(by, found, dates)
    return render(
        request,
        "batches/metrics_growth.html",
        {
            "by": by.value,
            "form": form,
            "table": table,
            "min_batches": MIN_BATCHES,
            "tables": table_links(signed_in_user(request), by, picked),
        },
    )


def on(day: date | None, otherwise: str) -> str:
    return otherwise if day is None else day_words(day)


def batch_link(batch_id: int | None) -> str:
    return "" if batch_id is None else reverse("batch", args=[batch_id])


def list_cells(each: Counted) -> tuple[tuple[str, str], ...]:
    """(text, link) for each column of one row behind a line."""
    batch = (each.shown_id, batch_link(each.batch_id))
    match each:
        case SessionCounted():
            cycle = "–" if each.cycle_days is None else str(each.cycle_days)
            used, made = (about(n, each.is_estimate) for n in (each.used, each.made))
            rest = [day_words(each.day), used, made, cycle]
        case Stay():
            if each.end is StayEnd.FINISHED:
                days = str(each.days)
            elif each.end is StayEnd.RUNNING:
                days = _("still running")
            else:
                days = _("ended without a time")
            rest = [day_words(each.entered_on), on(each.moved_on, _("not")), days]
        case LineCounted():
            if each.days is None:
                value = _("not yet") if each.end is LineEnd.NOT_YET else _("ended")
                there = ("–", "")
            else:
                value = str(weeks(each.days))
                there = (
                    f"{on(each.saleable_on, '')} · {each.saleable_shown_id}",
                    batch_link(each.saleable_batch_id),
                )
            return (batch, (day_words(each.started_on), ""), there, (value, ""))
    return (batch, *((text, "") for text in rest))


def list_heads(by: Growth) -> tuple[str, ...]:
    match by:
        case Growth.FACTOR:
            return (
                _("Parent batch"), _("Subcultured"), _("Used"), _("Made"),
                _("Cycle days"),
            )  # fmt: skip
        case Growth.STAGE:
            return (_("Batch"), _("Entered"), _("Moved on"), _("Days"))
        case Growth.SALEABLE:
            return (_("Top batch"), _("Started"), _("Saleable on"), _("Weeks"))


def summary(by: Growth, found: Sequence[Any]) -> tuple[str, ...]:
    """The line's own figures, in the table's words."""
    match by:
        case Growth.FACTOR:
            [factor] = factor_cells(found)
            count = ngettext("%(n)d session", "%(n)d sessions", factor.sessions)
            return (count % {"n": factor.sessions}, factor_words(factor))
        case Growth.STAGE:
            [stage] = stage_cells(found)
            return (entered_words(stage), moved_words(stage), days_words(stage))
        case Growth.SALEABLE:
            [sale] = saleable_cells(found)
            return (line_words(sale), weeks_words(sale))


def list_page(
    request: HttpRequest, by: Growth, period: Period, plant: tuple[int, str] | None
) -> HttpResponse:
    """What is behind one line, 50 a page (AC7)."""
    key, unit = request.GET.get("key", ""), request.GET.get("unit", "")
    found = behind(
        signed_in_user(request), by, period, key, unit, plant[0] if plant else None
    )
    page = Paginator(found, PAGE_SIZE).get_page(request.GET.get("page"))
    dates = chosen_dates(request)
    query = {"by": by.value, "key": key, "unit": unit, **dates, **kept_filters(request)}
    title = line_title(found[0])
    if plant and by is Growth.STAGE:  # the other lines are already a plant's
        title = f"{title} · {plant[1]}"
    heads = list_heads(by)
    total = None
    if by is Growth.FACTOR:
        [total] = factor_cells(found)  # type: ignore[arg-type]
    return render(
        request,
        "batches/metrics_growth_list.html",
        {
            "title": title,
            "unit": CountUnit(unit).label if unit else "",
            "summary": summary(by, found),
            "heads": heads,
            "rows": tuple(
                tuple(
                    (head, *cell)
                    for head, cell in zip(heads, list_cells(each), strict=True)
                )
                for each in page
            ),
            "total": total,
            "page": page,
            "query": urlencode(query),
            "back_href": list_back_href(request, by, dates),
        },
    )
