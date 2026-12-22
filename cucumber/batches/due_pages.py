"""What the due list shows (U2.2 design §5). Presentation only: the words of a
row and the page head. The rules are in `due.py`.
"""

from collections.abc import Sequence

from django.utils.formats import date_format
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from cucumber.batches.due import STARTED_BY_SUBCULTURE, DueRow, counts_of
from cucumber.batches.pages import batch_url, name_with_plant
from cucumber.core.kit import Column, Empty, Row, Table
from cucumber.references.fixed import count_words

DAY = "j M Y"  # 10 Oct 2026, in the page's language


def late_text(days_late: int) -> str:
    """`Due today` or `Overdue by 3 days`."""
    if not days_late:
        return _("Due today")
    return ngettext("Overdue by %(n)d day", "Overdue by %(n)d days", days_late) % {
        "n": days_late
    }


def since_text(row: DueRow) -> str:
    """`Subcultured 10 Nov 2026` or `Started 10 Nov 2026` (S5, F8)."""
    day = date_format(row.started_on, DAY)
    words = (
        _("Subcultured %(day)s")
        if row.started_by == STARTED_BY_SUBCULTURE
        else _("Started %(day)s")
    )
    return words % {"day": day}


def head_text(rows: Sequence[DueRow]) -> str:
    """`3 overdue · 2 due today`: batches, never units (F13)."""
    overdue, due_today = counts_of(rows)
    parts = []
    if overdue:
        parts.append(
            ngettext("%(n)d overdue", "%(n)d overdue", overdue) % {"n": overdue}
        )
    if due_today:
        parts.append(_("%(n)d due today") % {"n": due_today})
    return " · ".join(parts)


def tile_text(overdue: int) -> str:
    """The home tile: `Subculture due · 3 overdue` or `… · none overdue`."""
    if not overdue:
        return _("Subculture due · none overdue")
    return ngettext(
        "Subculture due · %(n)d overdue", "Subculture due · %(n)d overdue", overdue
    ) % {"n": overdue}


def table(rows: Sequence[DueRow], *, is_empty_because_no_days: bool) -> Table:
    """One row per batch, linked to it; cards on a phone (AC19)."""
    if is_empty_because_no_days:
        empty = Empty(
            _(
                "No stage has days between subcultures set yet."
                " The Owner sets them in Lists."
            )
        )
    else:
        empty = Empty(_("No Lab batch is due for a subculture."))
    return Table(
        columns=(
            Column(_("Batch"), is_main=True),
            Column(_("Stage")),
            Column(_("Units")),
            Column(_("Since")),
            Column(_("Due")),
            Column(_("Status")),
        ),
        rows=tuple(
            Row(
                cells=(
                    name_with_plant(row.batch),
                    row.batch.stage_id or "",
                    count_words(row.batch.count_unit, row.batch.live_count),
                    since_text(row),
                    date_format(row.due_on, DAY),
                    late_text(row.days_late),
                ),
                href=batch_url(row.batch.pk),
            )
            for row in rows
        ),
        empty=empty,
    )
