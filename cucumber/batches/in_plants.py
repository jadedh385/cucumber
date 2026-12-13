"""A batch's plants figure: the one place the rule lives (U5.8a design §4.1).

Pure, no reads. A vessel batch outside the Seeds stage counts as plants, one a
vessel, or plants-per-vessel each as an estimate; everything else keeps its
own unit. `reported_as` is the same rule for a queryset; a test runs both over
every combination (F1).
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from django.db.models import Q

from cucumber.references.fixed import SEED_STAGE, CountUnit

if TYPE_CHECKING:
    from cucumber.batches.models import Batch


@dataclass(frozen=True)
class Basis:
    unit: str  # the unit totals count in: "plant", or the stored unit kept apart
    per: int  # figure units per stored unit
    is_estimate: bool  # a plants-per-vessel number was used

    def of(self, qty: int) -> int:
        return qty * self.per


def basis(count_unit: str, stage: str | None, plants_per_vessel: int | None) -> Basis:
    """§4.1's table. `ValueError` for an unknown unit or a number below 1."""
    if count_unit not in CountUnit.values:
        raise ValueError(f"count_unit {count_unit!r} is not a count unit")
    if count_unit != CountUnit.VESSEL or stage == SEED_STAGE:
        return Basis(count_unit, 1, False)
    if plants_per_vessel is None:
        return Basis(CountUnit.PLANT, 1, False)
    if plants_per_vessel < 1:
        raise ValueError(f"plants_per_vessel must be at least 1: {plants_per_vessel}")
    return Basis(CountUnit.PLANT, plants_per_vessel, True)


def batch_basis(batch: "Batch") -> Basis:
    """`basis` for one batch row, with its stage today (F3)."""
    return basis(batch.count_unit, batch.stage_id, batch.plants_per_vessel)


def reported_as(unit: str) -> Q:
    """The batches whose figure is in `unit`. `~Q` keeps a null stage."""
    match unit:
        case CountUnit.PLANT:
            outside_seeds = Q(count_unit=CountUnit.VESSEL) & ~Q(stage_id=SEED_STAGE)
            return Q(count_unit=CountUnit.PLANT) | outside_seeds
        case CountUnit.VESSEL:
            return Q(count_unit=CountUnit.VESSEL, stage_id=SEED_STAGE)
        case CountUnit.MG | CountUnit.SEED:
            return Q(count_unit=unit)
        case _:
            raise ValueError(f"unit {unit!r} is not a count unit")
