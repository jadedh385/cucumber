"""U1.3 G2: what the batch tests share (design §11).

A batch is started through `start_batch`, so most tests stay red until G3
builds it. Where the count unit doesn't matter, a test uses U0.2b's
`intake_into_new_batch` instead, so it is red only for the rule it is about.
"""

import uuid
from collections.abc import Callable

import pytest
from django.contrib.auth.models import User

from cucumber.batches.models import Batch
from cucumber.batches.services import Start, start_batch
from cucumber.core.refusals import Refused
from cucumber.core.tests.rows import fetch_one
from cucumber.events.models import Event

# Every role's fixture, and who may start, split and close (G0 Q8).
WORKERS = ["tech", "supervisor", "admin"]
NOT_WORKERS = ["read_only", "no_role"]
VOID_REASON = "void_wrong_batch"  # seeded by references (U0.2a)


def a_start(**overrides: object) -> Start:
    """A valid Start: 12 vessels in Magenta boxes in the Lab at P2, 5 a vessel."""
    values: dict[str, object] = {
        "location_code": "lab",
        "stage_code": "P2",
        "count_unit": "vessel",
        "container_type_code": "magenta_box",
        "qty": 12,
        "plants_per_vessel": 5,
        **overrides,
    }
    return Start(**values)  # type: ignore[arg-type]


def started(by: User, plant: int, **overrides: object) -> int:
    """The id of a batch `by` started on `plant` (a fresh operation)."""
    saved = start_batch(uuid.uuid4(), by, plant, a_start(**overrides))
    [batch] = saved.batch_ids
    return batch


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
