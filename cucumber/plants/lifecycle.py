"""Moving a plant between statuses (U1.2 design §3, §4).

One service, `change_status`, holds the AC9 table and every rule; the pages
ask `moves_for` which buttons to show. The bodies come with G3 (U1.2 G2 stubs).
"""

from dataclasses import dataclass
from enum import StrEnum

from django.contrib.auth.models import User

from cucumber.plants.models import Plant, PlantStatus

G3 = "U1.2 G3"


class Move(StrEnum):
    PROMOTE = "promote"
    DEMOTE = "demote"
    RETIRE = "retire"
    BRING_BACK = "bring-back"
    VOID = "void"


# AC9, with Void from every status but Voided (Q2 at G1).
MOVES: dict[PlantStatus, frozenset[Move]] = {
    PlantStatus.CANDIDATE: frozenset({Move.RETIRE, Move.VOID}),
    PlantStatus.COLLECTION: frozenset({Move.PROMOTE, Move.RETIRE, Move.VOID}),
    PlantStatus.PORTFOLIO: frozenset({Move.DEMOTE, Move.RETIRE, Move.VOID}),
    PlantStatus.RETIRED: frozenset({Move.BRING_BACK, Move.VOID}),
    PlantStatus.VOIDED: frozenset(),
}


@dataclass(frozen=True)
class StatusChange:
    move: Move
    from_status: PlantStatus  # what the page showed (AC12)
    note: str = ""
    reason_code: str = ""  # retire and void only
    previewed_sku: str = ""  # promote only: what the page showed (AC2)


@dataclass(frozen=True)
class Outcome:
    plant: Plant
    sku_issued: str | None  # a new SKU, else None (AC3)
    already_done: bool  # the double tap (§4.5)


def moves_for(user: User, plant: Plant) -> tuple[Move, ...]:
    """The moves this person may make on this plant, in button order."""
    raise NotImplementedError(G3)


def preview_sku(plant: Plant) -> str:
    """The plant's own SKU, else the next one for its genus (AC1)."""
    raise NotImplementedError(G3)


def change_status(by: User, plant_id: int, change: StatusChange) -> Outcome:
    """Make one move (design §4.2)."""
    raise NotImplementedError(G3)
