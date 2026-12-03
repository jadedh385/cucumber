"""U1.11 design F4, §4, §11 #11: a change and a void at the same moment, and a
foreign key refused at commit.

The void saves and holds its lock; the change must wait for the batch's
lock, then judge the batch the void left. A check on an unlocked read would
see an open batch and change a voided one.

These tests commit, and the database is emptied after each, so they put back
the seed rows they need.

Red until G3: `change_container` is a stub.
"""

import threading
import time

import pytest
from django.db import transaction

from cucumber.batches.container import change_container
from cucumber.batches.tests.containers import a_change, container_of
from cucumber.core.refusals import Refused
from cucumber.core.tests.rows import as_system, make_plant, run
from cucumber.core.tests.stock import (
    intake_into_new_batch,
    make_staff,
    restore_reference_rows,
)
from cucumber.core.tests.trail import audit_mark, audit_rows_since
from cucumber.events.models import Event
from cucumber.events.services import Saved, void
from cucumber.events.tests.test_concurrency import (
    LOCK_HOLD_SECONDS,
    THREAD_TIMEOUT_SECONDS,
    at_the_same_moment,
)

pytestmark = pytest.mark.django_db(transaction=True)

VOID_REASON = "void_wrong_batch"
IN_JARS = "jar"  # intake_into_new_batch's container


@pytest.fixture
def ready() -> None:
    restore_reference_rows()
    with as_system():  # the containers these tests change into
        run(
            "INSERT INTO container_types (code, label, active)"
            " VALUES ('tray', 'Tray', true), ('grow_bag', 'Grow bag', true)"
            " ON CONFLICT DO NOTHING"
        )


@pytest.mark.usefixtures("ready")
def test_f4_a_void_saved_while_the_change_waits_wins_and_nothing_is_changed() -> None:
    admin = make_staff("admin", "admin")
    supervisor = make_staff("supervisor", "supervisor")
    batch = intake_into_new_batch(admin, make_plant(admin.pk), 10)
    intake = Event.objects.get(batch_id=batch, action="intake").pk
    mark = audit_mark()
    holding = threading.Event()

    def void_holds() -> Saved:
        try:
            with transaction.atomic():
                done = void(admin, intake, VOID_REASON)
                holding.set()
                time.sleep(LOCK_HOLD_SECONDS)
            return done
        finally:
            holding.set()

    def change_waits() -> object:
        assert holding.wait(THREAD_TIMEOUT_SECONDS)
        return change_container(supervisor, batch, a_change(code="tray", seen=IN_JARS))

    first, second = at_the_same_moment([void_holds, change_waits])

    assert isinstance(first, Saved), first
    assert isinstance(second, Refused), second
    assert second.rule == "batch_container_voided"
    assert container_of(batch) == (IN_JARS, None)
    changed = [
        row
        for row in audit_rows_since(mark, "batches")
        if "container_type_code" in (row.before or {})
    ]
    assert changed == []


@pytest.mark.usefixtures("ready")
def test_two_changes_from_one_form_at_once_save_one() -> None:
    """A→B and A→C drawn on the same page: the second waits, then is told the
    batch changed (F9); one change is on the trail."""
    supervisor = make_staff("supervisor", "supervisor")
    admin = make_staff("admin", "admin")
    batch = intake_into_new_batch(admin, make_plant(admin.pk), 10)
    mark = audit_mark()

    results = at_the_same_moment(
        [
            lambda: change_container(
                supervisor, batch, a_change(code="tray", seen=IN_JARS)
            ),
            lambda: change_container(
                admin, batch, a_change(code="grow_bag", seen=IN_JARS)
            ),
        ]
    )

    refusals = [r for r in results if isinstance(r, Refused)]
    assert [r.rule for r in refusals] == ["batch_container_changed"], results
    assert container_of(batch)[0] in {"tray", "grow_bag"}
    assert len(audit_rows_since(mark, "batches")) == 1


@pytest.mark.usefixtures("ready")
def test_a_bad_code_refused_by_the_foreign_key_at_commit_is_a_refusal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Design §11 #14: past the list check, the database still refuses, and
    `database_refusals` turns it into a refusal, not a 500."""
    monkeypatch.setattr(
        "cucumber.batches.container.check_active",
        lambda *args, **kwargs: None,
        raising=False,  # the stub doesn't import it yet
    )
    supervisor = make_staff("supervisor", "supervisor")
    batch = intake_into_new_batch(supervisor, make_plant(supervisor.pk), 10)

    with pytest.raises(Refused):
        change_container(supervisor, batch, a_change(code="no_such_box", seen=IN_JARS))

    assert container_of(batch) == (IN_JARS, None)
