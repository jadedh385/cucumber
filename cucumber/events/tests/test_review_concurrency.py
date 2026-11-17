"""U1.8 G2, F4: marks that commit at the same moment (design §2 F4, §9).

A review writes only `event_reviews` rows and locks no batch, so the unique
index `event_review_once` settles the races: two reviewers on the same items
get one row per event, and a review racing a Void both finish.

These tests commit, so they insert the reference rows they need (the
`test_concurrency.py` pattern). Red until G3: `review_items` is a stub.
"""

import uuid

import pytest
from django.contrib.auth.models import User

from cucumber.core.tests.rows import make_plant
from cucumber.core.tests.stock import (
    intake_into_new_batch,
    log,
    make_staff,
    restore_reference_rows,
)
from cucumber.events.models import Event, EventReview
from cucumber.events.reviews import Reviewed, review_items
from cucumber.events.services import void
from cucumber.events.tests.test_concurrency import at_the_same_moment

pytestmark = pytest.mark.django_db(transaction=True)


def set_up() -> tuple[User, User, User, list[uuid.UUID]]:
    """A Tech's three Outs waiting; an Admin and a Supervisor to check them."""
    restore_reference_rows()
    admin = make_staff("admin", "admin")
    supervisor = make_staff("supervisor_1", "supervisor")
    tech = make_staff("tech_1", "tech")
    batch = intake_into_new_batch(admin, make_plant(admin.pk), 10)
    outs = [log(tech, batch, "out", qty_out=1) for _ in range(3)]
    ids = [Event.objects.get(pk=out).operation_id for out in outs]
    return admin, supervisor, tech, ids


def test_f4_two_reviewers_marking_the_same_items_write_one_row_each_event() -> None:
    admin, supervisor, _, ids = set_up()

    results = at_the_same_moment(
        [lambda: review_items(admin, ids), lambda: review_items(supervisor, ids)]
    )

    assert all(isinstance(result, Reviewed) for result in results), results
    for operation_id in ids:
        assert EventReview.objects.filter(event__operation_id=operation_id).count() == 1
    saved = [set(result.saved) for result in results if isinstance(result, Reviewed)]
    assert set().union(*saved) == set(ids)
    # G4: each item is told "checked" to one reviewer only, "already" to the other.
    assert not saved[0] & saved[1]


def test_f4_a_review_racing_a_void_of_the_same_item_both_finish() -> None:
    _, supervisor, tech, ids = set_up()
    [out] = Event.objects.filter(operation_id=ids[0]).values_list("id", flat=True)

    results = at_the_same_moment(
        [
            lambda: review_items(supervisor, ids[:1]),
            lambda: void(tech, out, "void_duplicate_entry"),
        ]
    )

    assert not [result for result in results if isinstance(result, Exception)], results
    assert Event.objects.filter(voids_event_id=out).count() == 1
    assert EventReview.objects.filter(event_id=out).count() <= 1
