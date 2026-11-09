"""U1.3 design §5.2 (review F5): `can_void`, the Void tree as a yes or no.

The batch page shows Reopen only when voiding its Close would be allowed, so
a Tech past 10 minutes gets no button that always refuses. It must agree
with `check_void` in every case. Red until G3: `can_void` is a stub.
"""

import pytest
from django.contrib.auth.models import User

from cucumber.accounts.permissions import standing
from cucumber.core.refusals import Refused
from cucumber.core.tests.stock import intake_into_new_batch
from cucumber.events.models import Event
from cucumber.events.permissions import can_void, check_void
from cucumber.events.tests.test_event_permissions import saved_ago
from cucumber.plants.tests.conftest import OUTSIDE_THE_WINDOW

pytestmark = pytest.mark.django_db


def originals_of(event: int) -> list[Event]:
    operation = Event.objects.get(pk=event).operation_id
    return list(Event.objects.filter(operation_id=operation).order_by("id"))


def check_says(who: User, originals: list[Event]) -> bool:
    try:
        check_void(standing(who), originals)
    except Refused:
        return False
    return True


@pytest.mark.parametrize(
    ("person", "late", "allowed"),
    [
        ("tech", False, True),
        ("tech", True, False),
        ("other_tech", False, False),
        ("supervisor", True, True),
        ("admin", True, True),
    ],
    ids=["closer", "closer-late", "another-tech", "supervisor", "admin"],
)
def test_f5_can_void_agrees_with_check_void(
    tech: User,
    plant: int,
    person: str,
    late: bool,
    allowed: bool,
    request: pytest.FixtureRequest,
) -> None:
    batch = intake_into_new_batch(tech, plant, 3)
    event = Event.objects.get(batch_id=batch).pk
    if late:
        saved_ago(event, OUTSIDE_THE_WINDOW)
    who = request.getfixturevalue(person)
    originals = originals_of(event)

    assert can_void(standing(who), originals) is allowed
    assert check_says(who, originals) is allowed
