"""The words and facts of the event, Void and Correct pages (U1.4b §5.2–§5.4).

Presentation only: the rules live in the services (ADR-0001), and what a fix
would change comes from `events.previews`.
"""

from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Any

from django.utils.translation import gettext as _

from cucumber.batches.models import Batch
from cucumber.batches.pages import (
    entry_text,
    name_of,
    quantity_text,
    when_text,
    who_text,
)
from cucumber.core.dates import BANGKOK, week_words
from cucumber.core.kit import Detail, Fact
from cucumber.events.models import Action, Event
from cucumber.events.previews import BatchChange, FixPreview
from cucumber.events.projection import Effective
from cucumber.events.services import changes_unit_across
from cucumber.references.fixed import count_words

SALE_WORDS = "To fix the channel or order ID, void this Sale and log it again."
# A stage change and a Release have no field to correct: Void and re-enter (U1.6 F12).
NOT_CORRECTABLE = (
    Action.CLOSE,
    Action.VOID,
    Action.CORRECTION,
    Action.STAGE_CHANGE,
    Action.RELEASE,
)

# Each field a Correction page offers as "the quantity", by what the entry holds.
COUNTED, QTY_OUT, QTY_IN = "counted_qty", "qty_out", "qty_in"


def sale_words(events: Any) -> str:
    """The channel and order ID can't be corrected: void the Sale (U1.4a F6)."""
    return _(SALE_WORDS) if any(e.action == Action.SALE for e in events) else ""


# ------------------------------------------------------------- the event page


def event_facts(event: Event, *, shows_checked: bool) -> Detail:
    """The entry's facts; `Checked` is drawn by the template (it needs a colon)."""
    batch = event.batch
    facts = [
        Fact(_("Batch"), name_of(batch)),
        Fact(_("Plant"), f"{batch.plant.genus.name[0]}. {batch.plant.full_name}"),
        Fact(_("When"), when_text(event.occurred_at)),
        Fact(_("Week"), week_words(event.occurred_at.astimezone(BANGKOK).date())),
        Fact(_("Action"), str(Action(event.action).label)),
        Fact(_("Quantity"), quantity_text(event, batch.count_unit, {}) or "—"),
        Fact(_("Detail"), event.reason.label if event.reason else "—"),
        Fact(_("Done by"), who_text(event.staff)),
    ]
    if event.recorded_by_id not in (None, event.staff_id):
        facts.append(Fact(_("Entered by"), who_text(event.recorded_by)))
    return Detail(title=entry_text(event), facts=tuple(facts))


def fix_line(label: str, fix: Event) -> str:
    """`Voided on 2026-11-10 14:02 by Mali, Wrong batch.`"""
    reason = f", {fix.reason.label}" if fix.reason else ""
    return _("%(label)s on %(when)s by %(who)s%(reason)s.") % {
        "label": label,
        "when": when_text(fix.occurred_at),
        "who": who_text(fix.staff),
        "reason": reason,
    }


# --------------------------------------------------------------------- Void


def side_text(event: Event) -> str:
    """`the Split out of PHL004 · B001 (−5)`: one entry of several a Void takes back."""
    sign = "+" if event.qty_in else "−" if event.qty_out else ""
    qty = event.qty_in or event.qty_out or event.counted_qty or 0
    where = _("%(action)s %(joiner)s %(batch)s") % {
        "action": Action(event.action).label,
        "joiner": _("out of") if event.action == Action.SPLIT else _("of"),
        "batch": name_of(event.batch),
    }
    shown = f"{sign}{qty}" if sign or event.counted_qty is not None else "—"
    return _("the %(where)s (%(qty)s)") % {"where": where, "qty": shown}


def change_words(change: BatchChange, *, is_single: bool) -> str:
    """What happens to one batch: voided with it, reopens, or will hold."""
    name = name_of(change.batch)
    unit = change.batch.count_unit
    if change.becomes == "voided":
        return _("%(name)s is voided with it.") % {"name": name}
    if change.becomes == "open":
        return _("%(name)s reopens at %(held)s.") % {
            "name": name,
            "held": change.after,
        }
    held, now = count_words(unit, change.after), change.before
    if is_single:
        return _("It will hold %(held)s (now %(now)s).") % {"held": held, "now": now}
    return _("%(name)s will hold %(held)s (now %(now)s).") % {
        "name": name,
        "held": held,
        "now": now,
    }


def void_summary(preview: FixPreview) -> str:
    """What the check step says a Void takes back (§5.3)."""
    originals = preview.originals
    if len(originals) == 1:
        [event] = originals
        first = _("Void the %(entry)s (%(qty)s) on %(name)s?") % {
            "entry": entry_text(event),
            "qty": quantity_text(event, event.batch.count_unit, {}) or "—",
            "name": name_of(event.batch),
        }
    else:
        first = _("This voids %(n)d entries: %(list)s.") % {
            "n": len(originals),
            "list": _(" and ").join(side_text(event) for event in originals),
        }
    is_single = len(preview.changes) == 1
    parts = [change_words(change, is_single=is_single) for change in preview.changes]
    return " ".join(part for part in [first, *parts, sale_words(originals)] if part)


def void_done(batch: Batch) -> str:
    return _("Entry voided. %(name)s holds %(held)s.") % {
        "name": name_of(batch),
        "held": count_words(batch.count_unit, batch.live_count),
    }


# ------------------------------------------------------------------ Correct


@dataclass(frozen=True)
class Shape:
    """What a Correct page offers for one entry: the quantity it has, the date
    and time of day, and the stage when a Start's own Intake has one (F5)."""

    field: str  # the `Restated` field the quantity goes to
    label: str
    least: int
    qty: int
    day: date
    time_of_day: time
    stage: str | None
    has_stage: bool
    has_qty: bool = True  # False: unit-changing transfer, or cuttings


def shape_of(event: Event, current: Effective) -> Shape:
    """Which value is "the quantity" for this entry, and today's value of each."""
    moved = current.occurred_at.astimezone(BANGKOK)
    if current.counted_qty is not None:
        field, label, qty, least = COUNTED, _("Counted"), current.counted_qty, 0
    elif current.qty_out:
        field, label, qty, least = QTY_OUT, _("How many"), current.qty_out, 1
    else:
        arrived = event.action == Action.TRANSFER
        label = _("Moved in") if arrived else _("Started with")
        field, qty, least = QTY_IN, current.qty_in, 1
    own_intake = (
        event.action == Action.INTAKE
        and not Event.objects.filter(operation_id=event.operation_id)
        .exclude(pk=event.pk)
        .exists()
    )
    sides = list(Event.objects.filter(operation_id=event.operation_id))
    return Shape(
        has_qty=not (
            (event.action == Action.TRANSFER and changes_unit_across(sides))
            # Cuttings: the units' direction can't change (U5.11 F6).
            or (event.action == Action.SUBCULTURE and current.qty_out == 0)
        ),
        field=field,
        label=str(label),
        least=least,
        qty=qty,
        day=moved.date(),
        time_of_day=moved.time(),
        stage=current.stage_to,
        has_stage=own_intake and current.stage_to is not None,
    )


def moved_to(shape: Shape, day: date | None) -> datetime | None:
    """The new moment for a picked day, at the entry's own time; None if unchanged."""
    if day is None or day == shape.day:
        return None
    return datetime.combine(day, shape.time_of_day, tzinfo=BANGKOK)


def changed_words(shape: Shape, unit: str, data: dict[str, Any]) -> str:
    """`3 → 2 vessels, 2026-11-10 → 2026-11-12`: only what the form changes."""
    parts = []
    if shape.has_qty and data["qty"] != shape.qty:
        parts.append(f"{shape.qty} → {count_words(unit, data['qty'])}")
    if data["date"] not in (None, shape.day):
        parts.append(f"{shape.day.isoformat()} → {data['date'].isoformat()}")
    stage = data.get("stage") or None
    if shape.has_stage and stage and stage != shape.stage:
        parts.append(f"{shape.stage or '—'} → {stage}")
    return ", ".join(parts)


def paired_words(preview: FixPreview, event: Event, qty: int) -> str:
    """`PHL004 · B003 changes the same way (+5 → +4).` for the other side of a Split."""
    lines = []
    for other in preview.originals:
        if other.pk == event.pk:
            continue
        sign = "+" if other.qty_in else "−"
        lines.append(
            _("%(name)s changes the same way (%(old)s → %(new)s).")
            % {
                "name": name_of(other.batch),
                "old": f"{sign}{other.qty_in or other.qty_out}",
                "new": f"{sign}{qty}",
            }
        )
    return " ".join(lines)


def correct_summary(
    preview: FixPreview, event: Event, shape: Shape, data: dict[str, Any]
) -> str:
    """What the check step says a Correction changes (§5.4)."""
    unit = event.batch.count_unit
    first = _("Correct the %(entry)s on %(name)s: %(changes)s.") % {
        "entry": entry_text(event),
        "name": name_of(event.batch),
        "changes": changed_words(shape, unit, data),
    }
    own = next(c for c in preview.changes if c.batch.pk == event.batch_id)
    holds = change_words(own, is_single=True)
    changed_qty = shape.has_qty and data["qty"] != shape.qty
    parts = [
        first,
        holds,
        paired_words(preview, event, data["qty"]) if changed_qty else "",
        sale_words(preview.originals),
    ]
    return " ".join(part for part in parts if part)


def correct_done(batch: Batch) -> str:
    return _("Entry corrected. %(name)s holds %(held)s.") % {
        "name": name_of(batch),
        "held": count_words(batch.count_unit, batch.live_count),
    }
