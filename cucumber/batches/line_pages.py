"""The culture line page and the plant page's Lines table (U2.1 design §5).
They pick and word what `line` found; nothing is stored.
"""

from collections.abc import Iterable
from typing import Any

from django.core.paginator import Page, Paginator
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from cucumber.batches.line import (
    Contaminated,
    Line,
    LineRow,
    StageReached,
    quarantined,
    thrown_away,
)
from cucumber.batches.models import Batch, BatchStatus
from cucumber.batches.pages import (
    batch_url,
    count_text,
    history_rows,
    name_of,
    stage_text,
)
from cucumber.core.kit import Column, Empty, Row, Table
from cucumber.events.models import Action, Event
from cucumber.plants.pages import label_of, plant_url
from cucumber.references.fixed import count_words

TIMELINE_PAGE_SIZE = 100


def line_url(top_id: int, page: int | None = None) -> str:
    address = reverse("batch_line", args=[top_id])
    return address if page is None else f"{address}?page={page}"


def units_text(figures: dict[str, int]) -> str:
    """`40 plants · 3 vessels`: units apart, never one sum (AC7)."""
    return " · ".join(count_words(unit, figures[unit]) for unit in sorted(figures))


def days_text(days: int | None) -> str:
    if days is None:
        return "—"
    return ngettext("%(n)d day", "%(n)d days", days) % {"n": days}


def stage_line(each: StageReached, batches: dict[int, Batch]) -> tuple[str, str, str]:
    """(`P1 · 2026-10-06 · 20 days ·`, the batch's name, its address)."""
    words = (
        f"{each.stage} · {each.on.isoformat()} · {days_text(each.days_from_previous)} ·"
    )
    batch = batches[each.batch_id]
    return words, name_of(batch), batch_url(batch.pk)


def saleable_text(line: Line, is_open: bool) -> str:
    if line.days_to_saleable is not None:
        return _("Saleable: %(days)s from the first Intake") % {
            "days": days_text(line.days_to_saleable)
        }
    return _("Saleable: not yet") if is_open else _("Saleable: not reached")


def now_table(batches: Iterable[Batch]) -> Table:
    """The line's open batches, by number."""
    open_ones = sorted(
        (b for b in batches if b.status == BatchStatus.OPEN), key=lambda b: b.plant_seq
    )
    columns = (
        Column(_("Batch"), is_main=True),
        Column(_("Stage")),
        Column(_("Location")),
        Column(_("Count")),
    )
    rows = tuple(
        Row(
            cells=(
                name_of(batch),
                stage_text(batch.stage),
                batch.location.label,
                count_text(batch)
                + (f" · {_('Quarantined')}" if batch.quarantined else ""),
            ),
            href=batch_url(batch.pk),
        )
        for batch in open_ones
    )
    return Table(columns=columns, rows=rows, empty=Empty(_("No open batches.")))


def log_table(rows: Iterable[Contaminated], batches: dict[int, Batch]) -> Table:
    columns = (
        Column(_("When"), is_main=True),
        Column(_("Batch")),
        Column(_("What")),
        Column(_("Units")),
        Column(_("Reason")),
        Column(_("Note")),
    )
    return Table(
        columns=columns,
        rows=tuple(
            Row(
                cells=(
                    row.on.date().isoformat(),
                    name_of(batches[row.batch_id]),
                    _log_action(row, batches),
                    count_words(row.unit, row.qty) if row.qty else "—",
                    row.reason or "—",
                    row.note or "—",
                ),
                href=reverse("event", args=[row.event_id]),
            )
            for row in rows
        ),
        empty=Empty(_("No contamination recorded.")),
    )


def _log_action(row: Contaminated, batches: dict[int, Batch]) -> str:
    label = str(Action(row.action).label)
    if row.child_id is None:
        return label
    return f"{label} → {name_of(batches[row.child_id])}"


def transfer_sides_of_line(
    batch_ids: Iterable[int], events: list[Event]
) -> dict[Any, Event]:
    """For each Transfer on the page, the other side of it. One query over the
    line's Transfers, whether or not the page has one, so the page always reads
    the same number (AC12)."""
    own = Event.objects.filter(batch_id__in=list(batch_ids), action=Action.TRANSFER)
    sides = list(
        Event.objects.filter(
            operation_id__in=own.values("operation_id"), action=Action.TRANSFER
        ).select_related("batch__plant", "batch__location")
    )
    return {
        event.pk: other
        for event in events
        if event.action == Action.TRANSFER
        for other in sides
        if other.operation_id == event.operation_id and other.pk != event.pk
    }


def timeline(
    line: Line, batches: dict[int, Batch], wanted: str | None
) -> tuple[Table, Page[Any]]:
    """Every saved row of the line's batches, oldest first (F8, F9)."""
    found = (
        Event.objects.filter(batch_id__in=line.batch_ids)
        .select_related("staff", "recorded_by", "reason", "sale_channel")
        .order_by("occurred_at", "id")
    )
    page = Paginator(found, TIMELINE_PAGE_SIZE).get_page(wanted)
    events = list(page.object_list)
    voided = set(
        Event.objects.filter(
            batch_id__in=line.batch_ids, voids_event__isnull=False
        ).values_list("voids_event_id", flat=True)
    )
    rows = history_rows(
        events,
        batches,
        voided,
        line.count_differences,
        transfer_sides_of_line(line.batch_ids, events),
    )
    columns = (
        Column(_("When"), is_main=True),
        Column(_("Batch")),
        Column(_("Week")),
        Column(_("Action")),
        Column(_("Quantity")),
        Column(_("Detail")),
        Column(_("Who")),
    )
    with_batch = tuple(
        Row(
            cells=(row.cells[0], name_of(batches[event.batch_id]), *row.cells[1:]),
            href=row.href,
        )
        for event, row in zip(events, rows, strict=True)
    )
    empty = Empty(_("No history yet."))
    return Table(columns=columns, rows=with_batch, empty=empty), page


def page_context(line: Line, wanted: str | None) -> dict[str, Any]:
    """Everything `batches/line.html` shows. Two reads of its own: the line's
    batches (with plant, place and stage), and the timeline's."""
    batches = {
        batch.pk: batch
        for batch in Batch.objects.filter(pk__in=line.batch_ids).select_related(
            "plant", "location", "stage"
        )
    }
    top = batches[line.top_id]
    counted = [b for b in batches.values() if b.status != BatchStatus.VOIDED]
    open_batches = [b for b in counted if b.status == BatchStatus.OPEN]
    table, page = timeline(line, batches, wanted)
    thrown, apart = thrown_away(line.contaminated), quarantined(line.contaminated)
    last = page.paginator.num_pages
    return {
        "title": _("Line of %(batch)s") % {"batch": name_of(top)},
        "plant_url": plant_url(top.plant_id),
        "plant_label": label_of(top.plant),
        "plant_name": top.plant.full_name,
        "is_voided": line.is_voided,
        "started": _("Started %(day)s")
        % {"day": line.started_on.isoformat() if line.started_on else ""},
        "has_started": line.started_on is not None,
        "size": ngettext(
            "%(n)d batch, %(open)d open", "%(n)d batches, %(open)d open", len(counted)
        )
        % {"n": len(counted), "open": len(open_batches)},
        "stages": [stage_line(each, batches) for each in line.stages],
        "saleable": saleable_text(line, bool(open_batches)),
        "is_imported": line.is_imported,
        "now": now_table(batches.values()),
        "thrown_away": _("Thrown away: %(figures)s") % {"figures": units_text(thrown)}
        if thrown
        else "",
        "quarantined": _("Quarantined: %(figures)s") % {"figures": units_text(apart)}
        if apart
        else "",
        "log": log_table(line.contaminated, batches),
        "timeline": table,
        "page": page,
        "page_words": _("page %(n)d of %(total)d") % {"n": page.number, "total": last},
        "earlier_url": line_url(line.top_id, page.previous_page_number())
        if page.has_previous()
        else "",
        "later_url": line_url(line.top_id, page.next_page_number())
        if page.has_next()
        else "",
        "latest_url": line_url(line.top_id, last) if page.has_next() else "",
    }


def lines_table(rows: Iterable[LineRow], tops: dict[int, Batch]) -> Table:
    """The plant page's Lines, newest first (F12, §5.3)."""
    columns = (
        Column(_("Line"), is_main=True),
        Column(_("Started")),
        Column(_("Furthest stage")),
        Column(_("Open batches")),
        Column(_("Contaminated")),
    )
    return Table(
        columns=columns,
        rows=tuple(
            Row(
                cells=(
                    name_of(tops[row.top_id]),
                    row.started_on.isoformat(),
                    row.furthest_stage or "—",
                    str(row.open_batches),
                    units_text(row.thrown_away) or "—",
                ),
                href=line_url(row.top_id),
            )
            for row in rows
        ),
        empty=Empty(""),
    )
