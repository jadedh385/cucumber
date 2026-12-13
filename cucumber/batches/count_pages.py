"""What the Collection count page shows (U1.7 design §5.3, §5.4).

Presentation only: the words of a row, the check step and the done step.
No rule lives here.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

from django.utils.formats import date_format
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from cucumber.batches.models import Batch
from cucumber.batches.pages import batch_url, name_with_plant, plants_beside
from cucumber.events.counts import SheetRow
from cucumber.events.previews import CountLine
from cucumber.references.fixed import count_words

SHORT_DAY = "j M"  # 10 Oct, in the page's language


@dataclass(frozen=True)
class Group:
    """One place's rows: its label and its number fields, in sheet order."""

    place: str
    fields: list[Any]  # bound `count-<id>` fields


def row_facts(row: SheetRow) -> str:
    """`P2 · 24 vessels (about 120 plants) · Last counted 10 Oct · Overdue ·
    Quarantined` (U5.8a F10)."""
    batch = row.batch
    held = count_words(batch.count_unit, batch.live_count)
    if beside := plants_beside(batch):
        held = f"{held} ({beside})"
    facts = [batch.stage_id or "", held]
    if row.last_counted is None:
        facts.append(_("Never counted"))
    else:
        day = date_format(row.last_counted, SHORT_DAY)
        facts.append(_("Last counted %(day)s") % {"day": day})
    if row.is_overdue:
        facts.append(_("Overdue"))
    if batch.quarantined:
        facts.append(_("Quarantined"))
    return " · ".join(fact for fact in facts if fact)


def groups(form: Any, rows: Sequence[SheetRow]) -> list[Group]:
    """The rows under their place; a posted row no longer listed comes last."""
    found: dict[str, Group] = {}
    for row in rows:
        place = row.batch.location.label
        found.setdefault(place, Group(place, [])).fields.append(
            form[f"count-{row.batch.pk}"]
        )
    listed = {f"count-{row.batch.pk}" for row in rows}
    others = [form[name] for name in form.count_names if name not in listed]
    return [*found.values(), *([Group("", others)] if others else [])]


def overdue_text(n: int) -> str:
    """`4 overdue` or `none overdue`."""
    if not n:
        return _("none overdue")
    return ngettext("%(n)d overdue", "%(n)d overdue", n) % {"n": n}


def signed(n: int) -> str:
    """`+2`, `−4` (U+2212) or `0`."""
    return f"+{n}" if n > 0 else f"−{-n}" if n < 0 else "0"


def check_head(lines: Sequence[CountLine], day: date) -> str:
    """`3 counts on 2026-11-16.`"""
    return ngettext(
        "%(n)d count on %(day)s.", "%(n)d counts on %(day)s.", len(lines)
    ) % {"n": len(lines), "day": day.isoformat()}


def check_line(line: CountLine) -> str:
    """`PHL004 · B003 (Pink Princess) · Lab, P4: 40 → 38 vessels (−2) · differs`."""
    batch = line.batch
    place = ", ".join(p for p in (batch.location.label, batch.stage_id or "") if p)
    text = _("%(name)s · %(place)s: %(before)d → %(counted)s (%(difference)s)") % {
        "name": name_with_plant(batch),
        "place": place,
        "before": line.before,
        "counted": count_words(batch.count_unit, line.counted),
        "difference": signed(line.difference),
    }
    marks = [text]
    if line.difference:
        marks.append(_("differs"))
    if line.live_after != line.counted:  # a backdated sheet (§5.3)
        marks.append(_("now %(n)d") % {"n": line.live_after})
    if line.live_after == 0:
        marks.append(_("will be at 0"))
    return " · ".join(marks)


def saved_text(n: int) -> str:
    return ngettext("%(n)d count saved.", "%(n)d counts saved.", n) % {"n": n}


def at_zero_links(batches: Sequence[Batch]) -> list[tuple[str, str]]:
    """Each batch at 0 with its own Close page (F7)."""
    return [
        (name_with_plant(batch), batch_url(batch.pk, "batch_close"))
        for batch in batches
    ]
