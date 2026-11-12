"""U1.4a AC6, design §4, §9: two entries on one batch at the same moment.

`log_entry` locks the plant then the batch (`lock_parent`) before
`check_log`, so the second waits and is judged on what the first left: both
save when they fit, and the one that doesn't fit is told "Only N left".

These tests commit, and the database is emptied after each, so they put back
the seed rows they need, the new reasons and channel included.

Red until G3: `log_entry` is a stub, and `reasons` takes no `out` list yet.
"""

import threading
import time
import uuid

import pytest
from django.contrib.auth.models import User
from django.db import transaction

from cucumber.core.refusals import Refused
from cucumber.core.tests.rows import as_system, make_plant, run
from cucumber.core.tests.stock import (
    intake_into_new_batch,
    live_count,
    make_staff,
    restore_reference_rows,
)
from cucumber.events.entries import LogEntry, log_entry
from cucumber.events.models import Event
from cucumber.events.services import Saved
from cucumber.events.tests.test_concurrency import (
    LOCK_HOLD_SECONDS,
    THREAD_TIMEOUT_SECONDS,
    at_the_same_moment,
)

pytestmark = pytest.mark.django_db(transaction=True)

GIVEN_AWAY = "out_given_away"


@pytest.fixture
def ready() -> None:
    restore_reference_rows()
    with as_system():
        run("""
            INSERT INTO reasons (code, label, applies_to, active)
                VALUES ('out_given_away', 'Given away', 'out', true)
                ON CONFLICT DO NOTHING;
            INSERT INTO sale_channels (code, label, active)
                VALUES ('shopify', 'Shopify', true)
                ON CONFLICT DO NOTHING;
        """)


def taking(by: User, batch: int, qty: int, action: str = "out") -> Saved:
    needs = (
        {"sale_channel": "shopify", "order_id": "SO-1"}
        if action == "sale"
        else {"reason_code": GIVEN_AWAY}
    )
    return log_entry(uuid.uuid4(), by, batch, LogEntry(action, qty, **needs))  # type: ignore[arg-type]


@pytest.mark.usefixtures("ready")
def test_ac6_two_entries_that_fit_both_save() -> None:
    tech = make_staff("tech_1", "tech")
    other = make_staff("tech_2", "tech")
    batch = intake_into_new_batch(tech, make_plant(tech.pk), 10)

    results = at_the_same_moment(
        [lambda: taking(tech, batch, 4), lambda: taking(other, batch, 4, "sale")]
    )

    assert all(isinstance(r, Saved) for r in results), results
    assert live_count(batch) == 2


@pytest.mark.usefixtures("ready")
def test_ac6_the_second_that_doesnt_fit_is_told_what_is_left() -> None:
    """The first saves and holds its lock; the second must wait, then judge
    what is left. A check on an unlocked read would see 10, pass, and be
    refused later as `batch_count_not_negative`, not "Only 4 plants left"."""
    tech = make_staff("tech_1", "tech")
    other = make_staff("tech_2", "tech")
    batch = intake_into_new_batch(tech, make_plant(tech.pk), 10)
    holding = threading.Event()

    def first_holds() -> Saved:
        try:
            with transaction.atomic():
                done = taking(tech, batch, 6)
                holding.set()
                time.sleep(LOCK_HOLD_SECONDS)
            return done
        finally:
            holding.set()

    def second_waits() -> Saved:
        assert holding.wait(THREAD_TIMEOUT_SECONDS)
        return taking(other, batch, 6, "sale")

    first, second = at_the_same_moment([first_holds, second_waits])

    assert isinstance(first, Saved), first
    assert isinstance(second, Refused), second
    assert second.rule == "log_more_than_left"
    assert second.message == "Only 4 plants left."
    assert live_count(batch) == 4
    assert Event.objects.filter(batch_id=batch).count() == 2  # intake and one


@pytest.mark.usefixtures("ready")
def test_ac6_the_same_operation_sent_twice_at_once_saves_once() -> None:
    tech = make_staff("tech_1", "tech")
    batch = intake_into_new_batch(tech, make_plant(tech.pk), 10)
    operation = uuid.uuid4()
    entry = LogEntry("out", 3, reason_code=GIVEN_AWAY)

    results = at_the_same_moment([lambda: log_entry(operation, tech, batch, entry)] * 2)

    assert all(isinstance(r, Saved) for r in results), results
    saved = [r.already_saved for r in results if isinstance(r, Saved)]
    assert sorted(saved) == [False, True]
    assert live_count(batch) == 7
