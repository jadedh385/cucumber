"""What the U1.11 tests share (design §4, §5, §9, contracts in design §15).

A batch from `started` is PHL004 · B001: 12 vessels in Magenta boxes, about
5 plants each, Lab at P2, saved by whoever `started` is given.
"""

from datetime import timedelta

from cucumber.batches.container import ContainerChange
from cucumber.core.tests.rows import fetch_one
from cucumber.events.tests.test_event_permissions import with_triggers_off

NOW_IN = "magenta_box"  # a_start's container
NOW_LABEL = "Magenta box"
NEW = "jar"
NEW_LABEL = "Jar"
WHY = "Picked the wrong size"
ELEVEN_MINUTES = timedelta(minutes=11)


def a_change(
    code: str = NEW,
    estimate: int | None = None,
    reason: str = WHY,
    seen: str = NOW_IN,
) -> ContainerChange:
    return ContainerChange(code, estimate, reason, seen)


def saved_ago(batch: int, age: timedelta = ELEVEN_MINUTES) -> None:
    """Move the batch's `created_at` `age` into the past, by the database clock."""
    with_triggers_off(
        "batches",
        "UPDATE batches SET created_at = now() - %s WHERE id = %s",
        [age, batch],
    )


def container_of(batch: int) -> tuple[object, object]:
    """(container type, plants per vessel), read from the table."""
    row = fetch_one(
        "SELECT container_type_code, plants_per_vessel FROM batches WHERE id = %s",
        [batch],
    )
    return row[0], row[1]


def the_rest_of(batch: int) -> tuple[object, ...]:
    """Every other column of the batch: a container change leaves them be."""
    return fetch_one(
        "SELECT plant_id, plant_seq, parent_batch_id, origin, created_operation_id,"
        " location_code, stage_code, count_unit, quarantined, status, live_count,"
        " created_at, created_by, closed_at, voided_at"
        " FROM batches WHERE id = %s",
        [batch],
    )


def entries() -> tuple[object, ...]:
    """Events and operations: a container change writes neither."""
    return fetch_one(
        "SELECT (SELECT count(*) FROM events), (SELECT count(*) FROM operations)"
    )
