"""What the plant pages say about availability (U5.2 design §5).

Presentation only: the words for the answer `batches.availability` gives. No
rule lives here, and the page repeats no condition of its own.
"""

from dataclasses import dataclass

from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from cucumber.batches.availability import SellableDetail, Why
from cucumber.batches.pages import batch_url, stage_text
from cucumber.ids.formats import batch_short_name
from cucumber.plants.models import Plant, PlantStatus
from cucumber.references.fixed import count_words
from cucumber.references.lists import ListName
from cucumber.references.reading import all_items


@dataclass(frozen=True)
class Condition:
    label: str
    is_met: bool
    note: str = ""


@dataclass(frozen=True)
class CountedLine:
    text: str
    url: str
    count: str


@dataclass(frozen=True)
class Availability:
    summary: str
    reason: str
    conditions: tuple[Condition, ...]
    batches: tuple[CountedLine, ...]
    first_stage: str


def with_reserved(words: str, found: SellableDetail) -> str:
    """`… (3 reserved)`, unless something other than orders makes it "No"."""
    if not found.reserved or found.why is not None:
        return words
    return _("%(words)s (%(n)d reserved)") % {"words": words, "n": found.reserved}


def list_cell(detail: SellableDetail) -> str:
    """`Yes · 12 plants` or `No`; the reason is on the plant page (Q2 a)."""
    found = detail.sellable
    if found.units_available == 0:
        return with_reserved(_("No"), detail)
    words = count_words(
        found.selling_unit.count_unit, found.units_available, found.is_estimate
    )
    return with_reserved(_("Yes · %(amount)s") % {"amount": words}, detail)


def _reason(plant: Plant, found: SellableDetail) -> str:
    unit = found.sellable.selling_unit.count_unit
    match found.why:
        case Why.NOT_PORTFOLIO:
            status = PlantStatus(plant.status).label
            return _("Not in the Portfolio (status: %(status)s)") % {"status": status}
        case Why.NO_STOCK:
            return _("No batch is counted.")
        case Why.BELOW_MINIMUM:
            return _("Only %(short)s counted; %(needed)d are needed") % {
                "short": count_words(unit, found.units, found.sellable.is_estimate),
                "needed": found.minimum,
            }
    if found.reserved >= found.units:
        return _("All counted plants are reserved.")
    return ""


def _conditions(found: SellableDetail) -> tuple[Condition, ...]:
    unit = found.sellable.selling_unit.count_unit
    batches = len(found.batches)
    return (
        Condition(_("In the Portfolio"), found.is_portfolio),
        Condition(
            _("At least %(amount)s counted")
            % {"amount": count_words(unit, found.minimum)},
            found.meets_minimum,
            _("%(n)d counted") % {"n": found.units},
        ),
        Condition(
            _("At least one batch counted"),
            found.has_counted_batch,
            ngettext("%(n)d batch", "%(n)d batches", batches) % {"n": batches},
        ),
    )


def availability_section(plant: Plant, found: SellableDetail) -> Availability:
    unit = found.sellable.selling_unit.count_unit
    if found.sellable.units_available:
        words = count_words(
            unit, found.sellable.units_available, found.sellable.is_estimate
        )
        summary = _("Available to sell: Yes, %(amount)s") % {"amount": words}
    else:
        summary = _("Available to sell: No")
    summary = with_reserved(summary, found)
    places = all_items(ListName.LOCATIONS)
    stages = all_items(ListName.STAGES)
    lines = tuple(
        CountedLine(
            text=" ".join(
                (
                    batch_short_name(plant.sku_id, plant.pk, batch.plant_seq),
                    places[batch.location_id].label,
                    stage_text(stages[batch.stage_id]),
                )
            ),
            url=batch_url(batch.batch_id),
            count=count_words(unit, batch.plants, batch.is_estimate),
        )
        for batch in found.batches
    )
    return Availability(
        summary,
        _reason(plant, found),
        _conditions(found),
        lines,
        found.sellable.selling_unit.first_stage,
    )
