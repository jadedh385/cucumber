"""What the batch pages show, built from the services' data (U1.3 design §5).

Presentation only: which fact goes in which cell of the kit's `Table` and
`Detail`, and the words for what was saved. No rule lives here.
"""

from datetime import date, datetime, time
from typing import Any

from django.contrib.auth.models import User
from django.db.models import Exists, Max, OuterRef
from django.urls import reverse
from django.utils import timezone
from django.utils.functional import Promise
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy, ngettext

from cucumber.batches.in_plants import batch_basis
from cucumber.batches.models import Batch, BatchOrigin, BatchStatus
from cucumber.batches.services import EmptyBatch, media_of
from cucumber.core.dates import BANGKOK, bangkok_today, week_words
from cucumber.core.kit import (
    Column,
    Detail,
    Empty,
    Fact,
    Row,
    Table,
    item_text,
)
from cucumber.core.refusals import Refused, refuse
from cucumber.events.entries import LogEntry, Outcome
from cucumber.events.models import Action, Event, EventReview
from cucumber.events.projection import count_differences
from cucumber.ids.formats import batch_full_name, batch_short_name, plant_id
from cucumber.plants.models import Plant, PlantStatus
from cucumber.references.fixed import count_words
from cucumber.references.lists import ListName
from cucumber.references.models import Stage
from cucumber.references.reading import Item, item

WHEN_FORMAT = "%Y-%m-%d %H:%M"
NOON = time(12)


def batch_url(batch_pk: int, name: str = "batch") -> str:
    """The address of a batch page, by its URL name."""
    return reverse(name, args=[batch_pk])


def name_of(batch: Batch) -> str:
    """`PHL004 · B001`; the plant is read with the batch."""
    return batch_short_name(batch.plant.sku_id, batch.plant_id, batch.plant_seq)


def name_with_plant(batch: Batch) -> str:
    """`PHL004 · B001 (Pink Princess)`: the code is hard to place alone (U1.7)."""
    plant = batch.plant
    return batch_full_name(
        plant.sku_id, batch.plant_id, batch.plant_seq, plant.full_name
    )


def occurred_at(day: date) -> datetime | None:
    """A picked day as the event's time: now for today, else noon in Bangkok."""
    if day == bangkok_today():
        return None
    return datetime.combine(day, NOON, tzinfo=BANGKOK)


def stage_text(stage: Stage | Item | None) -> str:
    if stage is None:
        return "—"
    return stage.code if stage.label == stage.code else f"{stage.code} · {stage.label}"


def count_text(batch: Batch) -> str:
    return count_words(batch.count_unit, batch.live_count)


def plants_words(batch: Batch) -> str:
    """Its figure as reports add it: `about 60 plants`, `12 plants`, `6 vessels`
    for an S0 batch (U5.8a F8, F9)."""
    figure = batch_basis(batch)
    return count_words(figure.unit, figure.of(batch.live_count), figure.is_estimate)


def plants_beside(batch: Batch) -> str | None:
    """The plants figure beside a vessel count; None when the stored count is
    already the figure: plant, mg, seed and S0 batches (U5.8a F10)."""
    if batch_basis(batch).unit == batch.count_unit:
        return None
    return plants_words(batch)


def who_text(account: User) -> str:
    return account.first_name or account.email


def done_by_text(event: Event) -> str:
    """`Mali`, or `Mali (entered by Somchai)` when someone else typed it (N7)."""
    who = who_text(event.staff)
    if event.recorded_by_id in (None, event.staff_id):
        return who
    return _("%(who)s (entered by %(typist)s)") % {
        "who": who,
        "typist": who_text(event.recorded_by),
    }


def when_text(moment: datetime) -> str:
    return timezone.localtime(moment).strftime(WHEN_FORMAT)


def week_of(moment: datetime) -> str:
    """The week of `moment`'s Bangkok date, in the picker's own words, so a
    page and the picker can't disagree (U1.4a §5.4).
    """
    return week_words(timezone.localtime(moment, BANGKOK).date())


def status_text(batch: Batch) -> str:
    return str(BatchStatus(batch.status).label)


# ------------------------------------------------------------- the batch page


def medium_fact(batch: Batch) -> Fact:
    """`M009 · Banana mix`, the code linked to its recipe page; `—` with none."""
    code = media_of([batch])[batch.pk]
    medium = item(ListName.MEDIA_CODES, code) if code else None
    if medium is None:
        return Fact(_("Medium"), "—")
    words = item_text(ListName.MEDIA_CODES, medium, medium.code)
    return Fact(
        _("Medium"),
        medium.code,
        href=reverse("medium", args=[medium.code]),
        after=words.removeprefix(medium.code),
    )


def batch_facts(batch: Batch) -> Detail:
    """Title and the plain facts; links to the plant, parent and children are
    drawn by the template."""
    facts = [
        Fact(_("Plant"), f"{batch.plant.genus.name} {batch.plant.full_name}"),
        Fact(_("Location"), batch.location.label),
        Fact(_("Stage"), stage_text(batch.stage)),
        medium_fact(batch),
        Fact(_("Counts"), count_text(batch)),
        *([Fact(_("Plants"), beside)] if (beside := plants_beside(batch)) else []),
        Fact(_("Container type"), batch.container_type.label),
        *(
            [
                Fact(
                    _("Plants per vessel"),
                    _("about %(n)d plants each") % {"n": batch.plants_per_vessel},
                )
            ]
            if batch.plants_per_vessel
            else []
        ),
        Fact(_("Status"), status_text(batch)),
        Fact(
            _("Started by"),
            f"{who_text(batch.created_by)},",
            moment=when_text(batch.created_at),
        ),
        *([Fact(_("Closed"), when_text(batch.closed_at))] if batch.closed_at else []),
    ]
    return Detail(
        title=name_of(batch),
        line=" · ".join(
            [
                batch.location.label,
                stage_text(batch.stage),
                status_text(batch),
                *([_("Quarantined")] if batch.quarantined else []),
            ]
        ),
        facts=tuple(facts),
    )


def difference_text(difference: int) -> str:
    """`4 fewer`, `1 more` or `no change`: a count against the total before it."""
    if difference == 0:
        return _("no change")
    n = abs(difference)
    if difference < 0:
        return ngettext("%(n)d fewer", "%(n)d fewer", n) % {"n": n}
    return ngettext("%(n)d more", "%(n)d more", n) % {"n": n}


def parent_of(batches: dict[int, Batch], batch: Batch) -> Batch | None:
    """The batch's parent when it is among `batches`, else None."""
    if batch.parent_batch_id is None:
        return None
    return batches.get(batch.parent_batch_id)


def quantity_text(event: Event, unit: str, differences: dict[int, int]) -> str:
    """`+5 plants`, `−3 vessels` or `= 8 vessels (4 fewer)`; every number says its
    unit (AC7). A count has a difference only while it counts (not voided)."""
    if event.qty_in:
        return f"+{count_words(unit, event.qty_in)}"
    if event.qty_out:
        return f"−{count_words(unit, event.qty_out)}"
    if event.counted_qty is None:
        return ""
    text = f"= {count_words(unit, event.counted_qty)}"
    if event.pk in differences:
        text += f" ({difference_text(differences[event.pk])})"
    return text


def sold_text(batch: Batch, event: Event) -> str:
    """`Sold: 3 vessels, Shopify, SO-1042` (AC9)."""
    return _("Sold: %(held)s, %(channel)s, %(order)s") % {
        "held": count_words(batch.count_unit, event.qty_out),
        "channel": event.sale_channel.label if event.sale_channel else "",
        "order": event.order_id,
    }


ORIGIN_WORDS = {
    BatchOrigin.SUBCULTURE: gettext_lazy("Subculture of %(parent)s"),
    BatchOrigin.QUARANTINE: gettext_lazy("Quarantine of %(parent)s"),
    BatchOrigin.SPLIT: gettext_lazy("Split of %(parent)s"),
    BatchOrigin.TRANSFER: gettext_lazy("Transfer of %(parent)s"),
}


def moved_text(event: Event, other: Event | None) -> str:
    """`to PHL004 · B005 (Nursery)` / `from PHL004 · B001 (Lab)` (U1.6 §5.6)."""
    if other is None:
        return ""
    words = _("to %(other)s") if event.qty_out else _("from %(other)s")
    return words % {"other": f"{name_of(other.batch)} ({other.batch.location.label})"}


def transfer_sides(batch: Batch, events: list[Event]) -> dict[Any, Event]:
    """The other side of each transfer on the page, by the event it is the other
    side of: one query."""
    operations = {e.operation_id for e in events if e.action == Action.TRANSFER}
    others = (
        Event.objects.filter(operation_id__in=operations, action=Action.TRANSFER)
        .exclude(batch_id=batch.pk)
        .select_related("batch__plant", "batch__location")
    )
    by_operation = {other.operation_id: other for other in others}
    return {
        e.pk: by_operation[e.operation_id]
        for e in events
        if e.operation_id in by_operation
    }


def origin_text(batch: Batch, event: Event, parent: Batch | None) -> str:
    """`Subculture of PHL004 · B001` on a child's first Intake (U1.5 §5.6)."""
    words = ORIGIN_WORDS.get(BatchOrigin(batch.origin))
    is_first = event.operation_id == batch.created_operation_id
    if parent is None or words is None or not is_first:
        return ""
    return str(words) % {"parent": name_of(parent)}


def detail_text(
    batch: Batch,
    event: Event,
    parent: Batch | None = None,
    other: Event | None = None,
) -> str:
    """A sale's words, or the reason, the medium and the note (AC3, AC9);
    a transfer names its `other` side, unless it made this batch."""
    if event.action == Action.SALE:
        parts = [sold_text(batch, event), event.note]
    else:
        parts = [
            origin_text(batch, event, parent) or moved_text(event, other),
            (event.stage_to_id or "") if event.action == Action.STAGE_CHANGE else "",
            event.reason.label if event.reason else "",
            event.media_code_id or "",
            event.note,
        ]
    return " · ".join(part for part in parts if part) or "—"


def first_entry_words(refused: Refused) -> str:
    """ "First: Out of 2026-11-10 14:02." for a refusal that names an entry:
    below zero (U1.4b F1) or cuttings from nothing (U5.11 F3); else "".

    An id that no longer exists (a rolled-back backdated Split) gives no line.
    """
    named = ("batch_count_not_negative", "subculture_nothing_to_cut")
    if refused.rule not in named or not refused.event_ids:
        return ""
    event = Event.objects.filter(pk=refused.event_ids[0]).first()
    if event is None:
        return ""
    return _("First: %(entry)s.") % {"entry": entry_text(event)}


def entry_text(event: Event) -> str:
    """`<Action> of <when>`, e.g. `Out of 2026-11-10 14:02`."""
    return _("%(action)s of %(when)s") % {
        "action": Action(event.action).label,
        "when": when_text(event.occurred_at),
    }


def later_entries_words(refused: Refused) -> str:
    """The entries that block a Void, by action and date (U1.4b §6)."""
    if refused.rule != "void_has_later_events" or not refused.event_ids:
        return ""
    later = Event.objects.filter(pk__in=refused.event_ids).order_by("occurred_at", "id")
    return _("Later entries: %(entries)s.") % {
        "entries": ", ".join(entry_text(event) for event in later)
    }


def explained(refused: Refused) -> Refused:
    """The refusal as the page says it: a reason from the wrong list gets the
    reason words (the service's own rule is internal), and an entry or entries
    it is about are added."""
    if refused.rule == "event_reason_matches_action":
        return refuse("reason_wrong_list")
    line = first_entry_words(refused) or later_entries_words(refused)
    if not line:
        return refused
    return Refused(refused.rule, f"{refused.message} {line}", refused.event_ids)


def action_text(event: Event, is_voided: bool, is_unchecked: bool) -> str:
    """`Out`, `Out (voided)` or `Out · Not checked` (AC17)."""
    label = str(Action(event.action).label)
    if is_voided:
        return _("%(action)s (voided)") % {"action": label}
    return f"{label} · {_('Not checked')}" if is_unchecked else label


def history_rows(
    events: list[Event],
    batches: dict[int, Batch],
    voided: set[int],
    differences: dict[int, int],
    others: dict[Any, Event],
    *,
    marks_unchecked: bool = False,
) -> tuple[Row, ...]:
    """Rows from events already read, in the order given (U2.1 §4.2). Each
    event's batch, and its parent if read, come from `batches`. `others` is by
    the event it is the other side of."""
    return tuple(
        Row(
            cells=(
                when_text(event.occurred_at),
                week_of(event.occurred_at),
                action_text(
                    event,
                    event.pk in voided,
                    marks_unchecked and not getattr(event, "is_reviewed", True),
                ),
                quantity_text(event, batches[event.batch_id].count_unit, differences)
                or "—",
                detail_text(
                    batches[event.batch_id],
                    event,
                    parent_of(batches, batches[event.batch_id]),
                    others.get(event.pk),
                ),
                done_by_text(event),
            ),
            href=reverse("event", args=[event.pk]),
        )
        for event in events
    )


def batch_history(
    batch: Batch, parent: Batch | None = None, *, marks_unchecked: bool = False
) -> Table:
    """The batch's events, newest first; a voided one says so (§5.2, §5.4).

    Four queries however many events: the events (with the review mark as an
    `Exists`, for a reviewer), the voided ids, the effective events the
    count differences come from (AC20), and the other side of each transfer
    (U1.6 §5.6).
    """
    found = Event.objects.filter(batch_id=batch.pk)
    if marks_unchecked:
        found = found.annotate(
            is_reviewed=Exists(EventReview.objects.filter(event=OuterRef("pk")))
        )
    events = list(
        found.select_related("staff", "recorded_by", "reason", "sale_channel").order_by(
            "-occurred_at", "-id"
        )
    )
    voided = set(
        Event.objects.filter(batch_id=batch.pk, voids_event__isnull=False).values_list(
            "voids_event_id", flat=True
        )
    )
    differences = count_differences(Event.objects.effective_events(batch.pk))
    others = transfer_sides(batch, events)
    family = {batch.pk: batch}
    if parent is not None:
        family[parent.pk] = parent
    rows = history_rows(
        events, family, voided, differences, others, marks_unchecked=marks_unchecked
    )
    columns = (
        Column(_("When"), is_main=True),
        Column(_("Week")),
        Column(_("Action")),
        Column(_("Quantity")),
        Column(_("Detail")),
        Column(_("Who")),
    )
    return Table(columns=columns, rows=rows, empty=Empty(_("No history yet.")))


# ------------------------------------------------------------ the log pages (U1.4a)

LOG_TITLES: dict[str, Promise] = {
    Action.COUNT: gettext_lazy("Count"),
    Action.CONTAMINATION: gettext_lazy("Contamination"),
    Action.OUT: gettext_lazy("Out"),
    Action.SALE: gettext_lazy("Sale"),
    Action.LOSS: gettext_lazy("Loss"),
}


def log_title(action: str, name: str) -> str:
    return _("%(action)s %(name)s") % {"action": LOG_TITLES[action], "name": name}


def log_url(batch_pk: int, action: str) -> str:
    """The address of a log page: `/batches/<id>/<action>/`."""
    return batch_url(batch_pk, f"batch_{action}")


def holds_text(batch: Batch) -> str:
    """`Holds 12 vessels`."""
    return _("Holds %(held)s") % {"held": count_text(batch)}


def log_summary(
    batch: Batch, entry: LogEntry, outcome: Outcome, extra: str = ""
) -> str:
    """What the check step says will be saved (§5.3), worked out at the entry's
    own date; `extra` is the reason's or the channel's words."""
    name = name_of(batch)
    unit = batch.count_unit
    if entry.action == Action.COUNT:
        words = _(
            "%(name)s will be counted at %(held)s (was %(before)d, %(diff)s)."
        ) % {
            "name": name,
            "held": count_words(unit, entry.qty),
            "before": outcome.before,
            "diff": difference_text(outcome.after - outcome.before),
        }
        return words + later_text(outcome, unit)
    held = count_words(unit, entry.qty)
    if entry.action == Action.SALE:
        words = _("%(held)s will be sold from %(name)s (%(extra)s).")
    else:
        words = _("%(held)s will be taken out of %(name)s (%(extra)s).")
    words %= {"held": held, "name": name, "extra": extra}
    holding = _("It will hold %(held)s.") % {"held": count_words(unit, outcome.after)}
    return f"{words} {holding}{later_text(outcome, unit)}"


def later_text(outcome: Outcome, unit: str) -> str:
    """A backdated entry that a later one overrides says so (review 6)."""
    if outcome.live_after == outcome.after:
        return ""
    return " " + _("A later entry still sets it to %(held)s.") % {
        "held": count_words(unit, outcome.live_after)
    }


def sale_extra(channel: str, order_id: str) -> str:
    return _("%(channel)s, order %(order)s") % {"channel": channel, "order": order_id}


def done_text(batch: Batch, entry: LogEntry) -> str:
    """The flash after a save (§5.3, fixed at G2); the batch is read after it."""
    name = name_of(batch)
    unit = batch.count_unit
    held = count_words(unit, batch.live_count)
    taken = count_words(unit, entry.qty)
    if entry.action == Action.COUNT:
        # What was entered, not the batch's count now: a backdated Count may not set it.
        return _("%(name)s counted at %(held)s.") % {"name": name, "held": taken}
    if entry.action == Action.SALE:
        words = _("%(taken)s sold from %(name)s.")
    else:
        words = _("%(taken)s taken out of %(name)s.")
    words %= {"taken": taken, "name": name}
    return f"{words} " + _("It holds %(held)s.") % {"held": held}


# ------------------------------------------------------------ lists of batches

STATUS_ORDER = {BatchStatus.OPEN: 0, BatchStatus.CLOSED: 1, BatchStatus.VOIDED: 2}


def plant_batches(plant: Plant, *, open_only: bool = False) -> Table:
    """The plant's batches: open first, then closed, then voided, by number (§5.1).

    `open_only` drops the closed and voided ones (U1.8 UF4)."""
    found = Batch.objects.filter(plant_id=plant.pk).select_related(
        "plant", "location", "stage", "container_type"
    )
    if open_only:
        found = found.filter(status=BatchStatus.OPEN)
    ordered = sorted(
        found, key=lambda b: (STATUS_ORDER[BatchStatus(b.status)], b.plant_seq)
    )
    media = media_of(ordered)
    columns = (
        Column(_("Batch"), is_main=True),
        Column(_("Location")),
        Column(_("Stage")),
        Column(_("Medium")),
        Column(_("Count")),
        Column(_("Status")),
    )
    rows = tuple(
        Row(
            cells=(
                name_of(batch),
                batch.location.label,
                stage_text(batch.stage),
                media[batch.pk] or "—",
                count_text(batch),
                status_text(batch),
            ),
            href=batch_url(batch.pk),
        )
        for batch in ordered
    )
    words = _("No open batches.") if open_only else _("No batches yet.")
    return Table(columns=columns, rows=rows, empty=Empty(words))


def empty_table(found: list[EmptyBatch]) -> Table:
    """Open batches at 0, each linked to its Close page (§5.7)."""
    columns = (
        Column(_("Batch"), is_main=True),
        Column(_("Plant")),
        Column(_("Location")),
        Column(_("Stage")),
        Column(_("Reached 0")),
    )
    rows = tuple(
        Row(
            cells=(
                name_of(row.batch),
                f"{row.batch.plant.genus.name} {row.batch.plant.full_name}",
                row.batch.location.label,
                stage_text(row.batch.stage),
                timezone.localtime(row.reached_zero_at).strftime("%Y-%m-%d"),
            ),
            href=batch_url(row.batch.pk, "batch_close"),
        )
        for row in found
    )
    return Table(
        columns=columns, rows=rows, empty=Empty(_("No empty batches are open."))
    )


# ------------------------------------------------------------- Start's words


def next_name(plant: Plant) -> str:
    """The number the next batch will probably get; the done words say the real one."""
    top = Batch.objects.filter(plant_id=plant.pk).aggregate(top=Max("plant_seq"))["top"]
    return batch_short_name(plant.sku_id, plant.pk, (top or 0) + 1)


def start_summary(
    plant: Plant, data: dict[str, Any], location: str, container: str
) -> str:
    """What the check step says will be saved (§5.3, AC22)."""
    unit = data["count_unit"]
    held = count_words(unit, data["qty"])
    where = (
        _("%(location)s at %(stage)s") % {"location": location, "stage": data["stage"]}
        if data["stage"]
        else location
    )
    words = _("%(name)s will start in the %(where)s with %(held)s in %(container)s") % {
        "name": next_name(plant),
        "where": where,
        "held": held,
        "container": container,
    }
    if data["plants_per_vessel"]:
        words += ", " + _("about %(n)d plants each") % {"n": data["plants_per_vessel"]}
    summary = f"{words}."
    if plant.status == PlantStatus.CANDIDATE:
        summary += " " + _("%(plant)s becomes Collection.") % {
            "plant": plant_id(plant.pk)
        }
    return summary


def started_message(batch: Batch, was_candidate: bool) -> str:
    """The done words after Start (§8)."""
    words = _("%(name)s started with %(held)s.") % {
        "name": name_of(batch),
        "held": count_text(batch),
    }
    if was_candidate:
        words += " " + _("%(plant)s is now Collection.") % {
            "plant": plant_id(batch.plant_id)
        }
    return words
