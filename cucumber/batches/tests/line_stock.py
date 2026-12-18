"""What the U2.1 tests share: a culture line built through the services, so its
events are the real ones (design §10). Dates are counted back from today.
"""

import uuid
from dataclasses import dataclass

from django.contrib.auth.models import User

from cucumber.batches.tests.growth_measured import (
    ago,
    event_on,
    jars,
    moved,
    started_on,
    subcultured,
)
from cucumber.core.tests.stock import log
from cucumber.events.models import Action, Event
from cucumber.events.moves import transfer
from cucumber.events.services import split
from cucumber.events.subculture import quarantine
from cucumber.events.tests.test_move_services import a_move

FUNGAL = "contamination_fungal"  # seeded (references 0012)
LOSS_ROT = "loss_rot"


@dataclass(frozen=True)
class Stock:
    """The first line: PHL004 · B001 and the five batches below it, and a
    second line of the same plant that must stay out of the first's page."""

    plant: int
    top: int
    first_child: int  # at P2 from day 20, at A1 from day 5
    second_child: int  # P1; 2 vessels of it went to quarantine
    split_child: int
    quarantined: int
    transfer_child: int  # starts at A1 today
    other_top: int  # the second line

    @property
    def batches(self) -> set[int]:
        return {
            self.top, self.first_child, self.second_child,
            self.split_child, self.quarantined, self.transfer_child,
        }  # fmt: skip


def built_line(tech: User, plant: int) -> Stock:
    """Intake (P0, day 60) → P1 (day 40) → Subculture into 2 children (day 30)
    → one child P2 (day 20), A1 (day 5) → Split, Quarantine and a Transfer child
    at A1; then a second line of the plant."""
    top = started_on(tech, plant, 60, stage_code="P0", qty=100)
    moved(tech, top, "P1", days=40)
    first, second = subcultured(
        tech, top, used=10, children=2, per_child=5, days=30, stage_code="P1"
    )
    moved(tech, first, "P2", days=20)
    moved(tech, first, "A1", days=5)
    [split_child] = split(uuid.uuid4(), tech, first, 1, "shelf").batch_ids
    [apart] = quarantine(uuid.uuid4(), tech, second, 2).batch_ids
    [carried] = transfer(
        uuid.uuid4(), tech, first,
        a_move(qty=1, stage_code="A1", media_code=None),
    ).batch_ids  # fmt: skip
    return Stock(
        plant, top, first, second, split_child, apart, carried, jars(tech, plant, 10)
    )


def contaminate(
    tech: User, batch: int, qty: int, days: int = 0, note: str = "", **values: object
) -> int:
    """A Contamination of `qty` units dated `days` ago; its event id."""
    event = log(tech, batch, "contamination", qty_out=qty, note=note, **values)
    if days:
        event_on(event, ago(days))
    return event


def lost(tech: User, batch: int, qty: int, days: int = 0, note: str = "") -> int:
    event = log(tech, batch, "loss", qty_out=qty, reason_code=LOSS_ROT, note=note)
    if days:
        event_on(event, ago(days))
    return event


def released(tech: User, batch: int, days: int = 0) -> int:
    event = log(tech, batch, "release")
    if days:
        event_on(event, ago(days))
    return event


def quarantine_event_of(parent: int) -> Event:
    return Event.objects.get(batch_id=parent, action=Action.QUARANTINE)


def reason_of(event_id: int) -> str:
    """The words of the event's reason."""
    reason = Event.objects.select_related("reason").get(pk=event_id).reason
    assert reason is not None
    return reason.label
