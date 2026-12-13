"""What the U5.1a tests share (design §4, contracts in design §15)."""

import uuid
from datetime import date, datetime, time

from django.contrib.auth.models import User

from cucumber.batches.metrics import By, Cell, Period, cells, metric_batches

# U5.8a: vessels count as plants in reports; with no number, one plant each.
from cucumber.batches.tests.conftest import started_unnumbered as started
from cucumber.core.dates import BANGKOK
from cucumber.core.tests.stock import log
from cucumber.events.subculture import subculture_session
from cucumber.events.tests.test_event_permissions import with_triggers_off
from cucumber.events.tests.test_subculture_services import a_session, children_of

ALL_TIME = Period(None, None)
FUNGAL = "contamination_fungal"


def contaminate(by: User, batch: int, qty: int) -> None:
    log(by, batch, "contamination", qty_out=qty, reason_code=FUNGAL)


def five_batches(by: User, plant: int, **overrides: object) -> list[int]:
    """AC1's hand fixture, before anything is thrown: 5 batches of 20 vessels."""
    return [started(by, plant, **({"qty": 20} | overrides)) for _ in range(5)]


def five_used_55_made(by: User, parent: int) -> list[int]:
    """AC4's hand fixture: 5 used, 5 new batches of 11 plants."""
    session = a_session(taken=5, children=5, per_child=11)
    subculture_session(uuid.uuid4(), by, parent, session)
    return [child.pk for child in children_of(parent)]


def moved_to(batch: int, when: datetime) -> None:
    """Set-up: every entry of `batch` so far is dated `when`, which the 7-day
    window would refuse today."""
    with_triggers_off(
        "events",
        "UPDATE events SET occurred_at = %s, recorded_at = %s WHERE batch_id = %s",
        [when, when, batch],
    )


def on_day(batch: int, day: date) -> None:
    moved_to(batch, datetime.combine(day, time(12), tzinfo=BANGKOK))


def table(by_user: User, by: By, period: Period = ALL_TIME) -> tuple[Cell, ...]:
    return cells(metric_batches(by_user, by, period), by)


def ids(by_user: User, by: By, period: Period = ALL_TIME) -> set[int]:
    return {each.counted.batch_id for each in metric_batches(by_user, by, period)}
