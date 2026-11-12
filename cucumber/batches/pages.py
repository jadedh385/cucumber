"""What the batch pages show, built from the services' data (U1.3 design §5).

Presentation only: which fact goes in which cell of the kit's `Table` and
`Detail`, and the words for what was saved. No rule lives here.
"""

from datetime import date, datetime, time
from typing import Any

from django.contrib.auth.models import User
from django.db.models import Max
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _

from cucumber.batches.models import Batch, BatchStatus
from cucumber.batches.services import EmptyBatch
from cucumber.core.dates import BANGKOK, bangkok_today
from cucumber.core.kit import Column, Detail, Empty, Fact, Row, Table
from cucumber.events.models import Action, Event
from cucumber.ids.formats import batch_short_name, plant_id
from cucumber.plants.models import Plant, PlantStatus
from cucumber.references.fixed import count_words
from cucumber.references.models import Stage

WHEN_FORMAT = "%Y-%m-%d %H:%M"
NOON = time(12)


def batch_url(batch_pk: int, name: str = "batch") -> str:
    """The address of a batch page, by its URL name."""
    return reverse(name, args=[batch_pk])


def name_of(batch: Batch) -> str:
    """`PHL004 · B001`; the plant is read with the batch."""
    return batch_short_name(batch.plant.sku_id, batch.plant_id, batch.plant_seq)


def occurred_at(day: date) -> datetime | None:
    """A picked day as the event's time: now for today, else noon in Bangkok."""
    if day == bangkok_today():
        return None
    return datetime.combine(day, NOON, tzinfo=BANGKOK)


def stage_text(stage: Stage | None) -> str:
    if stage is None:
        return "—"
    return stage.code if stage.label == stage.code else f"{stage.code} · {stage.label}"


def count_text(batch: Batch) -> str:
    return count_words(batch.count_unit, batch.live_count)


def what_it_holds(batch: Batch) -> str:
    """`8 vessels · Magenta box · about 5 plants each`."""
    parts = [count_text(batch), batch.container_type.label]
    if batch.plants_per_vessel:
        parts.append(_("about %(n)d plants each") % {"n": batch.plants_per_vessel})
    return " · ".join(parts)


def who_text(account: User) -> str:
    return account.first_name or account.email


def when_text(moment: datetime) -> str:
    return timezone.localtime(moment).strftime(WHEN_FORMAT)


def week_of(moment: datetime) -> str:
    """The ISO week of `moment`'s Bangkok date, `2026-W46` (U1.4a §5.4)."""
    raise NotImplementedError("U1.4a G3")


def status_text(batch: Batch) -> str:
    return str(BatchStatus(batch.status).label)


# ------------------------------------------------------------- the batch page


def batch_facts(batch: Batch) -> Detail:
    """Title and the plain facts; links to the plant, parent and children are
    drawn by the template."""
    facts = [
        Fact(_("Plant"), f"{batch.plant.genus.name} {batch.plant.full_name}"),
        Fact(_("Location"), batch.location.label),
        Fact(_("Stage"), stage_text(batch.stage)),
        Fact(_("Counts"), count_text(batch)),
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
            f"{who_text(batch.created_by)}, {when_text(batch.created_at)}",
        ),
        *([Fact(_("Closed"), when_text(batch.closed_at))] if batch.closed_at else []),
    ]
    return Detail(
        title=name_of(batch),
        line=" · ".join(
            [batch.location.label, stage_text(batch.stage), status_text(batch)]
        ),
        facts=tuple(facts),
    )


def quantity_text(event: Event) -> str:
    if event.qty_in:
        return f"+{event.qty_in}"
    if event.qty_out:
        return f"−{event.qty_out}"
    return "" if event.counted_qty is None else f"= {event.counted_qty}"


def batch_history(batch: Batch) -> Table:
    """The batch's events, newest first; a voided one says so (§5.2)."""
    events = list(
        Event.objects.filter(batch_id=batch.pk)
        .select_related("staff")
        .order_by("-occurred_at", "-id")
    )
    voided = {
        voided_id
        for voided_id in Event.objects.filter(
            batch_id=batch.pk, voids_event__isnull=False
        ).values_list("voids_event_id", flat=True)
    }
    rows = tuple(
        Row(
            cells=(
                when_text(event.occurred_at),
                _("%(action)s (voided)") % {"action": Action(event.action).label}
                if event.pk in voided
                else str(Action(event.action).label),
                quantity_text(event) or "—",
                who_text(event.staff),
                event.note or "—",
            ),
            href="",
        )
        for event in events
    )
    columns = (
        Column(_("When"), is_main=True),
        Column(_("Action")),
        Column(_("Quantity")),
        Column(_("Who")),
        Column(_("Note")),
    )
    return Table(columns=columns, rows=rows, empty=Empty(_("No history yet.")))


# ------------------------------------------------------------ lists of batches

STATUS_ORDER = {BatchStatus.OPEN: 0, BatchStatus.CLOSED: 1, BatchStatus.VOIDED: 2}


def plant_batches(plant: Plant) -> Table:
    """The plant's batches: open first, then closed, then voided, by number (§5.1)."""
    found = Batch.objects.filter(plant_id=plant.pk).select_related(
        "plant", "location", "stage", "container_type"
    )
    ordered = sorted(
        found, key=lambda b: (STATUS_ORDER[BatchStatus(b.status)], b.plant_seq)
    )
    columns = (
        Column(_("Batch"), is_main=True),
        Column(_("Location")),
        Column(_("Stage")),
        Column(_("Count")),
        Column(_("Status")),
    )
    rows = tuple(
        Row(
            cells=(
                name_of(batch),
                batch.location.label,
                stage_text(batch.stage),
                count_text(batch),
                status_text(batch),
            ),
            href=batch_url(batch.pk),
        )
        for batch in ordered
    )
    return Table(columns=columns, rows=rows, empty=Empty(_("No batches yet.")))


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
