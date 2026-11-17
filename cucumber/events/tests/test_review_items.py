"""U1.8 G2: marking items checked, one or many (design §4.2, §9, §14).

AC7 one item with a note; AC8 several in one transaction, already-checked and
voided ones skipped and named, one the reviewer may not check refusing the
whole save; AC9 ids sent by hand; AC10 a resend; F7 an unknown id; F8 at most
25; F23 / S-3 the note checked by the service; S-1 / S-2 nothing named that
the reviewer could not have seen.

Red until G3: `review_items` is a stub raising `NotImplementedError("U1.8 G3")`,
and the two new rules have no words yet.
"""

import uuid

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.test.utils import CaptureQueriesContext

from cucumber.core.refusals import MESSAGES, Refused
from cucumber.core.tests.stock import (
    days_ago,
    intake_into_new_batch,
    live_count,
    log,
    new_lab_batch,
    not_allowed,
    refused,
    save,
    subculture_entries,
)
from cucumber.events.models import Event, EventReview
from cucumber.events.reviews import (
    REVIEW_MAX_ITEMS,
    Reviewed,
    review,
    review_items,
)
from cucumber.events.services import correct, void

pytestmark = pytest.mark.django_db

ZERO_WIDTH_SPACE = "​"
LONGEST_NOTE = 500


def operation_of(event_id: int) -> uuid.UUID:
    return Event.objects.get(pk=event_id).operation_id


def rows() -> list[tuple[int, int, str]]:
    """Every review row: (event, reviewer, note)."""
    return list(
        EventReview.objects.order_by("event_id").values_list(
            "event_id", "reviewer_id", "note"
        )
    )


def events_as_they_are() -> list[tuple[object, ...]]:
    return list(Event.objects.order_by("id").values_list())


@pytest.fixture
def stock(plant: int, admin: User) -> int:
    """A Nursery batch of 100 the Admin took in three days ago: checked as saved."""
    return intake_into_new_batch(admin, plant, 100, occurred_at=days_ago(3, 9))


@pytest.fixture
def three(stock: int, tech: User) -> list[uuid.UUID]:
    """Three Tech Outs waiting, each its own item."""
    return [operation_of(log(tech, stock, "out", qty_out=1)) for _ in range(3)]


# ------------------------------------------------------------------ the words
@pytest.mark.parametrize(
    ("rule", "words"),
    [
        ("review_too_many", "Mark at most 25 entries at a time."),
        ("review_item_unknown", "That entry can't be checked. Nothing was saved."),
        # A-4: the existing words stay as they are.
        ("review_not_allowed",
         "You can't review this entry; it waits for another reviewer."),
        ("event_review_once", "This entry has already been reviewed."),
    ],
)  # fmt: skip
def test_s6_each_rule_has_its_words(rule: str, words: str) -> None:
    assert MESSAGES[rule] == words


def test_f8_the_most_in_one_save_is_the_page_size() -> None:
    assert REVIEW_MAX_ITEMS == 25


# ---------------------------------------------------------------- AC7: one item
def test_ac7_one_item_marks_every_waiting_event_of_its_action(
    plant: int, admin: User, tech: User, supervisor: User
) -> None:
    parent = new_lab_batch(admin, plant, 10)
    subculture = save(tech, *subculture_entries(parent, plant))
    counts_before = [live_count(batch) for batch in (parent, *subculture.batch_ids)]
    events_before = events_as_they_are()

    done = review_items(supervisor, [subculture.operation_id], note="looks right")

    assert done == Reviewed(saved=(subculture.operation_id,), already=(), voided=())
    assert rows()[-4:] == [
        (event, supervisor.pk, "looks right") for event in sorted(subculture.event_ids)
    ]
    assert events_as_they_are() == events_before  # append-only (rule 8)
    assert [live_count(b) for b in (parent, *subculture.batch_ids)] == counts_before


def test_ac7_the_review_row_carries_the_reviewer_and_the_time(
    three: list[uuid.UUID], supervisor: User
) -> None:
    review_items(supervisor, three[:1])

    row = EventReview.objects.get(event__operation_id=three[0])
    assert row.reviewer_id == supervisor.pk
    assert row.reviewed_at is not None


# ---------------------------------------------------------- AC8: several at once
def test_ac8_several_items_save_together(
    three: list[uuid.UUID], supervisor: User
) -> None:
    done = review_items(supervisor, three)

    assert set(done.saved) == set(three)
    assert EventReview.objects.count() == 1 + 3  # the Admin's intake, then three


def test_ac8_one_checked_meanwhile_is_skipped_and_named_the_rest_save(
    three: list[uuid.UUID], supervisor: User, admin: User
) -> None:
    review(admin, three[1])

    done = review_items(supervisor, three)

    assert set(done.saved) == {three[0], three[2]}
    assert done.already == (three[1],)
    assert EventReview.objects.get(event__operation_id=three[1]).reviewer_id == admin.pk


def test_ac8_one_voided_meanwhile_is_skipped_and_named_as_voided(
    stock: int, three: list[uuid.UUID], tech: User, supervisor: User
) -> None:
    gone = log(tech, stock, "out", qty_out=1)
    void(tech, gone, "void_duplicate_entry")

    done = review_items(supervisor, [*three, operation_of(gone)])

    assert set(done.saved) == set(three)
    assert done.voided == (operation_of(gone),)
    assert not EventReview.objects.filter(event_id=gone).exists()


def test_ac8_one_the_supervisor_may_not_check_refuses_the_whole_save(
    stock: int, three: list[uuid.UUID], supervisor: User, other_supervisor: User
) -> None:
    theirs = operation_of(log(other_supervisor, stock, "out", qty_out=1))
    before = rows()

    with refused("review_not_allowed"):
        review_items(supervisor, [*three, theirs])

    assert rows() == before


def test_ac8_a_void_ticked_by_a_supervisor_is_a_403_and_nothing_is_written(
    stock: int, three: list[uuid.UUID], tech: User, supervisor: User
) -> None:
    undone = log(tech, stock, "out", qty_out=1)
    the_void = void(tech, undone, "void_duplicate_entry")
    before = rows()

    with not_allowed("role_not_allowed"):
        review_items(supervisor, [*three, the_void.operation_id])

    assert rows() == before


def test_f7_an_unknown_id_refuses_the_whole_save(
    three: list[uuid.UUID], supervisor: User
) -> None:
    before = rows()

    with refused("review_item_unknown"):
        review_items(supervisor, [*three, uuid.uuid4()])

    assert rows() == before


def test_f8_more_than_25_is_refused(
    plant: int, admin: User, tech: User, supervisor: User
) -> None:
    batch = intake_into_new_batch(admin, plant, 100)
    ids = [operation_of(log(tech, batch, "out", qty_out=1)) for _ in range(26)]
    before = rows()

    with refused("review_too_many"):
        review_items(supervisor, ids)
    assert rows() == before

    assert len(review_items(supervisor, ids[:25]).saved) == 25


def test_f8_a_repeated_id_is_marked_once(
    three: list[uuid.UUID], supervisor: User
) -> None:
    done = review_items(supervisor, [three[0], three[0]])

    assert done.saved == (three[0],)
    assert EventReview.objects.filter(event__operation_id=three[0]).count() == 1


# ------------------------------------------------- AC9, S-1: ids sent by hand
@pytest.fixture
def not_for_the_supervisor(
    stock: int, tech: User, supervisor: User, other_supervisor: User
) -> dict[str, uuid.UUID]:
    """Items a Supervisor never sees, whatever they post."""
    fixed = log(tech, stock, "out", qty_out=2)
    undone = log(tech, stock, "out", qty_out=1)
    return {
        "own": operation_of(log(supervisor, stock, "out", qty_out=1)),
        "another supervisor's": operation_of(
            log(other_supervisor, stock, "out", qty_out=1)
        ),
        "saved by another supervisor": operation_of(
            log(other_supervisor, stock, "out", qty_out=1, staff_id=tech.pk)
        ),
        "own correction": correct(
            supervisor, fixed, "correction_wrong_quantity", qty_out=1
        ).operation_id,
        "a void": void(tech, undone, "void_duplicate_entry").operation_id,
    }  # fmt: skip


@pytest.mark.parametrize(
    "kind",
    ["own", "another supervisor's", "saved by another supervisor", "own correction"],
)
def test_ac9_a_supervisor_posting_an_item_not_theirs_is_refused(
    not_for_the_supervisor: dict[str, uuid.UUID], kind: str, supervisor: User
) -> None:
    before = rows()

    with refused("review_not_allowed"):
        review_items(supervisor, [not_for_the_supervisor[kind]])

    assert rows() == before


def test_ac9_a_supervisor_posting_a_void_is_not_allowed(
    not_for_the_supervisor: dict[str, uuid.UUID], supervisor: User
) -> None:
    before = rows()

    with not_allowed("role_not_allowed"):
        review_items(supervisor, [not_for_the_supervisor["a void"]])

    assert rows() == before


def test_s1_an_item_out_of_scope_is_refused_even_when_nothing_of_it_waits(
    stock: int, supervisor: User, other_supervisor: User, admin: User
) -> None:
    """Never "Already checked" for an item the reviewer could not have seen."""
    theirs = operation_of(log(other_supervisor, stock, "out", qty_out=1))
    review(admin, theirs)

    with refused("review_not_allowed"):
        review_items(supervisor, [theirs])


def test_s1_the_refusal_names_no_entry(
    stock: int, supervisor: User, other_supervisor: User
) -> None:
    theirs = operation_of(log(other_supervisor, stock, "out", qty_out=1))

    with pytest.raises(Refused) as caught:
        review_items(supervisor, [theirs])

    assert "PHL" not in str(caught.value)
    assert getattr(caught.value, "event_ids", ()) in ((), None)


def test_ac9_the_owner_checks_anything_a_supervisor_may_not(
    not_for_the_supervisor: dict[str, uuid.UUID], admin: User
) -> None:
    done = review_items(admin, list(not_for_the_supervisor.values()))

    assert set(done.saved) == set(not_for_the_supervisor.values())


@pytest.mark.parametrize("who", ["tech", "read_only", "no_role"])
def test_ac2_anyone_else_may_not_mark(
    three: list[uuid.UUID], who: str, request: pytest.FixtureRequest
) -> None:
    with not_allowed("role_not_allowed"):
        review_items(request.getfixturevalue(who), three)


# --------------------------------------------------------- AC10: twice or resent
def test_ac10_a_resend_saves_once_and_says_already_checked(
    three: list[uuid.UUID], supervisor: User
) -> None:
    review_items(supervisor, three)
    after_first = rows()

    again = review_items(supervisor, three)

    assert (again.saved, set(again.already), again.voided) == ((), set(three), ())
    assert rows() == after_first


# ------------------------------------------------------- F23, S-3: the note
def test_f23_a_note_past_500_characters_is_refused(
    three: list[uuid.UUID], supervisor: User
) -> None:
    before = rows()
    with refused("reason_note_too_long"):
        review_items(supervisor, three[:1], note="x" * (LONGEST_NOTE + 1))
    assert rows() == before


def test_f23_a_note_with_a_hidden_character_is_refused(
    three: list[uuid.UUID], supervisor: User
) -> None:
    before = rows()
    with refused("split_note_chars"):
        review_items(supervisor, three[:1], note=f"ok{ZERO_WIDTH_SPACE}")
    assert rows() == before


def test_f23_a_note_is_saved_tidied(three: list[uuid.UUID], supervisor: User) -> None:
    review_items(supervisor, three[:1], note="  looks   right  ")

    assert EventReview.objects.get(event__operation_id=three[0]).note == "looks right"


def test_f23_the_one_item_review_checks_the_note_too(
    three: list[uuid.UUID], supervisor: User
) -> None:
    with refused("reason_note_too_long"):
        review(supervisor, three[0], note="x" * (LONGEST_NOTE + 1))


# ------------------------------------------------ A-1: `review` keeps its answers
def test_a1_review_of_an_unknown_id_still_says_already_reviewed(
    supervisor: User,
) -> None:
    with refused("event_review_once"):
        review(supervisor, uuid.uuid4())


def test_a1_review_of_a_voided_item_says_already_reviewed(
    stock: int, tech: User, supervisor: User
) -> None:
    gone = log(tech, stock, "out", qty_out=1)
    void(tech, gone, "void_duplicate_entry")

    with refused("event_review_once"):
        review(supervisor, operation_of(gone))


# ----------------------------------------------------------------- the queries
def queries_to_mark(who: User, ids: list[uuid.UUID]) -> int:
    with CaptureQueriesContext(connection) as queries:
        review_items(who, ids)
    return len(queries)


def test_a_save_takes_the_same_queries_for_1_or_25_items(
    plant: int, admin: User, tech: User, supervisor: User
) -> None:
    batches = [intake_into_new_batch(admin, plant, 5) for _ in range(26)]
    ids = [operation_of(log(tech, batch, "out", qty_out=1)) for batch in batches]

    one = queries_to_mark(supervisor, ids[:1])
    many = queries_to_mark(supervisor, ids[1:])

    assert one == many
