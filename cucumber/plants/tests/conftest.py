"""U1.1 G2: what the plant registry tests share (design §13); U1.2 G2 adds
the status-move helpers (U1.2 design §11).

The `plants_add` flag is off everywhere by migration (design §8); local and
the test suite switch it on in their fixtures, so most tests ask for
`adding_on`. Genera: the U0.2a seeds (HYA Hoya, PHL Philodendron, ALC
Alocasia), plus a two-word genus and a switched-off one added here.
"""

from collections.abc import Callable, Iterable
from datetime import timedelta

import pytest
from django.contrib.auth.models import Group, User
from waffle.models import Flag

from cucumber.core.audit import Reason
from cucumber.core.management.commands.cucumber_flag import ALWAYS_OFF
from cucumber.core.refusals import Refused
from cucumber.core.tests.rows import (
    db_now,
    fetch_one,
    give_sku,
    insert,
    make_plant,
    make_vendor,
    update,
)
from cucumber.core.tests.stock import make_staff
from cucumber.core.tests.trail import (
    DUPLICATE_ENTRY,
    NO_LONGER_GROWN,
    NO_LONGER_USED,
    as_system,
)
from cucumber.ids.formats import plant_id
from cucumber.plants.lifecycle import Move, StatusChange
from cucumber.plants.models import Plant, PlantStatus, PlantStatusChange
from cucumber.plants.services import NewPlant

PLANTS_ADD = "plants_add"
TWO_WORD_GENUS = ("DIO", "Dionaea Muscipula")  # a two-word genus name (§3 step 3)
SWITCHED_OFF_GENUS = ("ANT", "Anthurium")
OUTSIDE_THE_WINDOW = timedelta(minutes=11)  # FIX_WINDOW is 10 minutes


def set_plants_add(everyone: bool | None, groups: Iterable[Group] = ()) -> None:
    """The flag as `cucumber_flag` leaves it: every other switch off."""
    with as_system():
        flag, _ = Flag.objects.update_or_create(
            name=PLANTS_ADD, defaults={**ALWAYS_OFF, "everyone": everyone}
        )
        flag.groups.set(groups)


@pytest.fixture
def adding_on(db: None) -> None:
    set_plants_add(True)


@pytest.fixture
def adding_off(db: None) -> None:
    set_plants_add(False)


@pytest.fixture
def two_word_genus(db: None) -> str:
    code, name = TWO_WORD_GENUS
    with as_system():
        insert("genera", {"code": code, "name": name, "active": True}, "code")
    return code


@pytest.fixture
def switched_off_genus(db: None) -> str:
    code, name = SWITCHED_OFF_GENUS
    with as_system(Reason(NO_LONGER_USED)):
        insert("genera", {"code": code, "name": name, "active": False}, "code")
    return code


# Real V.2 names behind design §7's table (genus word taken off), plus
# unrelated ones that must not match; by genus code.
V2_NAMES: list[tuple[str, str]] = [
    ("PHL", "Pink Princess"),
    ("PHL", "'Pink Princess' x 'White Knight'"),
    ("PHL", "Jose Bueno"),
    ("PHL", "gloriosum"),
    ("PHL", "Black Cardinal"),
    ("ALC", "Stingray"),
    ("ALC", "Dragon Scale"),
    ("HYA", "carnosa Snowball"),
    ("HYA", "burmanii Humpty Doo"),
    ("HYA", "Pink Silver"),
    ("MON", "deliciosa Thai Constellation variegated"),
]


@pytest.fixture
def v2_plants(user: int) -> dict[str, int]:
    """The names above as Collection plants; each plant's id by its name."""
    with as_system():
        insert("genera", {"code": "MON", "name": "Monstera", "active": True}, "code")
    return {
        name: make_plant(user, genus_code=genus, full_name=name)
        for genus, name in V2_NAMES
    }


def a_plant(**overrides: object) -> NewPlant:
    """A valid form: a Philodendron we hold, given as a gift."""
    values: dict[str, object] = {
        "genus_code": "PHL",
        "full_name": "erubescens 'Pink Princess'",
        "held": True,
        "source": "gift",
        "source_note": "",
        "notes": "",
        **overrides,
    }
    return NewPlant(**values)  # type: ignore[arg-type]


def plant_made_by(who: User, minutes_ago: float = 0, **overrides: object) -> int:
    """A plant row `who` registered `minutes_ago` by the database clock."""
    return make_plant(
        who.pk, created_at=db_now() - timedelta(minutes=minutes_ago), **overrides
    )


def linked_plant(who: User, **overrides: object) -> int:
    """A purchased plant the Admin has linked to a vendor and a Zoho reference."""
    values: dict[str, object] = {
        "source": "purchase",
        "vendor_id": make_vendor(),
        "zoho_ref": "ZR-77",
        "created_at": db_now(),
        **overrides,
    }
    return make_plant(who.pk, **values)


def label_of(plant: Plant) -> str:
    """The label staff see: the SKU, else the `PLT` number (SOP §2 principle 3)."""
    return plant.sku_id or plant_id(plant.pk)


def plant_count() -> int:
    return int(str(fetch_one("SELECT count(*) FROM plants")[0]))


# ------------------------------------------------- U1.2: status moves (§11)
# The AC9 table typed in again, so the service can't pass with a wrong MOVES.
ALLOWED: dict[str, set[Move]] = {
    "candidate": {Move.RETIRE, Move.VOID},
    "collection": {Move.PROMOTE, Move.RETIRE, Move.VOID},
    "portfolio": {Move.DEMOTE, Move.RETIRE, Move.VOID},
    "retired": {Move.BRING_BACK, Move.VOID},
    "voided": set(),
}
# Where each move lands; Bring back of a plant with no history and a source
# goes to Collection (§4.4).
TARGET = {
    Move.PROMOTE: "portfolio",
    Move.DEMOTE: "collection",
    Move.RETIRE: "retired",
    Move.BRING_BACK: "collection",
    Move.VOID: "voided",
}
REASON_FOR = {Move.RETIRE: NO_LONGER_GROWN, Move.VOID: DUPLICATE_ENTRY}
NOTE = "checked by hand"
# Each move from a status that allows it, for the per-role tests.
FROM_FOR = {
    Move.PROMOTE: "collection",
    Move.DEMOTE: "portfolio",
    Move.RETIRE: "collection",
    Move.BRING_BACK: "retired",
    Move.VOID: "collection",
}
NON_ADMINS = ["supervisor", "tech", "read_only", "no_role"]


def plant_in(status: str, by: int, sku: str | None = None, **overrides: object) -> int:
    """A plant in `status`; a Portfolio plant gets `sku` (PHL004 if none)."""
    if status != "portfolio":
        plant = make_plant(by, status=status, **overrides)
        if sku is not None:
            give_sku(plant, sku, by)
        return plant
    plant = make_plant(by, **overrides)
    give_sku(plant, sku or "PHL004", by)
    with as_system():
        update("plants", plant, {"status": "portfolio"})
    return plant


def moved_before(
    plant: int,
    from_status: str,
    to_status: str,
    by: User,
    minutes_ago: float = 0,
    sku: str | None = None,
    reason: str | None = None,
) -> None:
    """A history row written straight into the table, `minutes_ago` back."""
    values = {
        "plant_id": plant,
        "from_status": from_status,
        "to_status": to_status,
        "sku_assigned": sku,
        "changed_by": by.pk,
        "changed_at": db_now() - timedelta(minutes=minutes_ago),
        "reason": reason,
    }
    insert("plant_status_changes", values)


def a_change(move: Move, from_status: str, **overrides: object) -> StatusChange:
    """A valid change: a note, and a listed reason for Retire and Void."""
    values: dict[str, object] = {
        "note": "" if move is Move.PROMOTE else NOTE,
        "reason_code": REASON_FOR.get(move, ""),
        **overrides,
    }
    return StatusChange(move, PlantStatus(from_status), **values)  # type: ignore[arg-type]


def status_of(plant: int) -> tuple[str, str | None]:
    stored = Plant.objects.get(pk=plant)
    return stored.status, stored.sku_id


def history_of(plant: int) -> list[PlantStatusChange]:
    return list(PlantStatusChange.objects.filter(plant_id=plant).order_by("id"))


@pytest.fixture
def other_admin(db: None) -> User:
    return make_staff("admin_2", "admin")


def refusal_of(call: Callable[[], object]) -> Refused:
    """The refusal `call` raised, so a test can check its rule and words."""
    with pytest.raises(Refused) as caught:
        call()
    return caught.value
