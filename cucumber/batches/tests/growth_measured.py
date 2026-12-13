"""What the U5.1b tests share (design §4, contracts in design §15)."""

import uuid
from datetime import date, datetime, time, timedelta

from django.contrib.auth.models import User

from cucumber.batches.metrics import Period

# U5.8a: vessels count as plants in reports; with no number, one plant each.
from cucumber.batches.tests.conftest import started_unnumbered as started
from cucumber.core.dates import BANGKOK, bangkok_today
from cucumber.events.models import Action, Event
from cucumber.events.moves import stage_change
from cucumber.events.subculture import session_batches, subculture_session
from cucumber.events.tests.test_event_permissions import with_triggers_off
from cucumber.events.tests.test_subculture_services import a_session

ALL_TIME = Period(None, None)


def ago(days: int) -> date:
    return bangkok_today() - timedelta(days=days)


def event_on(event_id: int, day: date) -> None:
    """Set-up: one event is dated noon on `day`, which the 7-day window would
    refuse today."""
    when = datetime.combine(day, time(12), tzinfo=BANGKOK)
    with_triggers_off(
        "events",
        "UPDATE events SET occurred_at = %s, recorded_at = %s WHERE id = %s",
        [when, when, event_id],
    )


def entry_of(batch: int) -> int:
    return Event.objects.filter(batch_id=batch).order_by("id")[0].pk


def started_on(by: User, plant: int, days: int, **overrides: object) -> int:
    """A batch whose entry is dated `days` ago."""
    batch = started(by, plant, **overrides)
    if days:
        event_on(entry_of(batch), ago(days))
    return batch


def jars(by: User, plant: int, days: int = 0, **overrides: object) -> int:
    """A parent of 100 vessels, so many sessions fit."""
    return started_on(by, plant, days, **({"qty": 100} | overrides))


def subcultured(
    by: User,
    parent: int,
    used: int = 1,
    children: int = 1,
    per_child: int = 1,
    days: int = 0,
    **overrides: object,
) -> list[int]:
    """One session, children counting vessels like the parent; their ids. The
    subculture and the children's entries are dated `days` ago."""
    operation = uuid.uuid4()
    session = a_session(
        taken=used,
        children=children,
        per_child=per_child,
        **({"count_unit": "vessel"} | overrides),
    )
    subculture_session(operation, by, parent, session)
    made = [batch.pk for batch in session_batches(operation)]
    if days:
        taken = Event.objects.get(operation_id=operation, action=Action.SUBCULTURE)
        for each in (taken.pk, *map(entry_of, made)):
            event_on(each, ago(days))
    return made


def moved(by: User, batch: int, stage: str, days: int = 0) -> int:
    """A stage change dated `days` ago; its event id."""
    operation = uuid.uuid4()
    stage_change(operation, by, batch, stage)
    event = Event.objects.get(operation_id=operation).pk
    if days:
        event_on(event, ago(days))
    return event
