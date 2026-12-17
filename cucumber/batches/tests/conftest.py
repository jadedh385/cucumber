"""U1.3 G2: what the batch tests share (design §11).

A batch is started through `start_batch`, so most tests stay red until G3
builds it. Where the count unit doesn't matter, a test uses U0.2b's
`intake_into_new_batch` instead, so it is red only for the rule it is about.
"""

import uuid
from collections.abc import Callable
from dataclasses import replace
from unittest.mock import patch

import pytest
from django.contrib.auth.models import User

from cucumber.batches import services
from cucumber.batches.models import Batch
from cucumber.batches.services import Start, start_batch
from cucumber.core.refusals import Refused
from cucumber.core.tests.rows import fetch_one
from cucumber.events.models import Event
from cucumber.references.fixed import CountUnit

# Every role's fixture, and who may start, split and close (G0 Q8).
WORKERS = ["tech", "supervisor", "admin"]
NOT_WORKERS = ["read_only", "no_role"]
VOID_REASON = "void_wrong_batch"  # seeded by references (U0.2a)


def a_start(**overrides: object) -> Start:
    """A valid Start: 12 vessels in Magenta boxes in the Lab at P2, 5 a vessel,
    on medium M001 (needed in the Lab before P4, U1.7 AC17)."""
    values: dict[str, object] = {
        "location_code": "lab",
        "stage_code": "P2",
        "count_unit": "vessel",
        "container_type_code": "magenta_box",
        "qty": 12,
        "plants_per_vessel": 5,
        "media_code": "M001",
        **overrides,
    }
    return Start(**values)  # type: ignore[arg-type]


def started(by: User, plant: int, **overrides: object) -> int:
    """The id of a batch `by` started on `plant` (a fresh operation).

    An `mg` start is an old lot: `start_batch` refuses `mg` since U5.10, so its
    `mg` check is lifted for this one start (the rest of `check_start` still
    runs, on `seed`, which is also not counted in vessels). Old lots are
    everywhere in the tests because the database still allows them.
    """
    start = a_start(**overrides)
    real = services.check_start
    old_lot = start.count_unit == CountUnit.MG
    with patch.object(
        services,
        "check_start",
        (lambda s: real(replace(s, count_unit=CountUnit.SEED))) if old_lot else real,
    ):
        saved = start_batch(uuid.uuid4(), by, plant, start)
    [batch] = saved.batch_ids
    return batch


def started_old_mg(by: User, plant: int, **overrides: object) -> int:
    """An old `mg` lot, as staff started them before U5.10 retired the unit."""
    return started(by, plant, **{**overrides, "count_unit": CountUnit.MG})


def started_unnumbered(by: User, plant: int, **overrides: object) -> int:
    """`started` with no plants-per-vessel number: reports count its vessels as
    one plant each, so their sums stay the stored count (U5.8a)."""
    return started(by, plant, **({"plants_per_vessel": None} | overrides))


def batch_of(batch: int) -> Batch:
    return Batch.objects.get(pk=batch)


def counted_as(batch: int) -> tuple[object, ...]:
    """(count unit, container type, plants per vessel), read from the table."""
    return fetch_one(
        "SELECT count_unit, container_type_code, plants_per_vessel"
        " FROM batches WHERE id = %s",
        [batch],
    )


def written() -> tuple[int, int]:
    """How many batches and events exist: unchanged means nothing was saved."""
    return Batch.objects.count(), Event.objects.count()


def plant_status(plant: int) -> str:
    return str(fetch_one("SELECT status FROM plants WHERE id = %s", [plant])[0])


def refusal_of(call: Callable[[], object]) -> Refused:
    """The refusal `call` raised, so a test can check its rule and words."""
    with pytest.raises(Refused) as caught:
        call()
    return caught.value


def close_event_of(batch: int) -> int:
    return Event.objects.get(batch_id=batch, action="close").pk


# ------------------------------------------------ U1.4b: the Void and Correct pages
@pytest.fixture
def fix_plant(user: int) -> int:
    """A Portfolio plant, PHL004, so its batches read `PHL004 · Bnnn`."""
    from cucumber.plants.tests.conftest import plant_in

    return plant_in("portfolio", user, sku="PHL004")


@pytest.fixture
def fix_batch(tech: User, fix_plant: int) -> int:
    """PHL004 · B001: 12 vessels, Lab at P2, started by the Tech."""
    return started(tech, fix_plant)


@pytest.fixture
def fix_out(tech: User, fix_batch: int) -> int:
    """An Out of 3 vessels by the Tech, today: the batch holds 9."""
    from cucumber.events.entries import LogEntry, log_entry

    entry = LogEntry("out", 3, reason_code="out_given_away")
    [event] = log_entry(uuid.uuid4(), tech, fix_batch, entry).event_ids
    return event
