"""U5.11 AC1–AC3, AC8–AC10, AC12, design F1–F3, F6, F10, §6: a subculture with
0 units taken (cuttings). The plants stay in the parent.

The parent is PHL004 · B001 from `started`: 12 vessels in Magenta boxes, Lab
at P2. `cuttings()` takes 0 and makes 3 new batches of 10 plants.

Red until G3: 0 taken is refused as `log_qty_range`, the database refuses the
row, the two new words don't exist and `first_empty_cut` is a stub.
"""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from django.contrib.auth.models import User

from cucumber.batches.models import Batch
from cucumber.batches.tests.conftest import started
from cucumber.core.refusals import MESSAGES, Refused
from cucumber.core.tests.stock import days_ago, live_count, refused
from cucumber.events.counts import CountSheet, count_sheet
from cucumber.events.entries import LogEntry, log_entry
from cucumber.events.models import Event
from cucumber.events.previews import preview_subculture
from cucumber.events.projection import Effective, first_empty_cut
from cucumber.events.services import correct, void
from cucumber.events.subculture import Session, session_batches, subculture_session
from cucumber.events.tests.test_subculture_services import (
    FUNGAL,
    a_session,
    children_of,
    everything,
    parent,
    refused_session,
    run_session,
)
from cucumber.plants.tests.conftest import plant_in

pytestmark = pytest.mark.django_db

__all__ = ["parent"]  # a fixture, used by name

VOID_REASON = "void_wrong_batch"
DATE_REASON = "correction_wrong_date"
QTY_REASON = "correction_wrong_quantity"
NOTHING = "subculture_nothing_to_cut"
NONE_TAKEN = "subculture_none_taken"

NEW_WORDS = {
    NONE_TAKEN: (
        "No units were taken, so none can be contaminated. Leave this empty, or"
        " log a Contamination or Quarantine on the batch."
    ),
    NOTHING: "The batch would hold nothing when cuttings were taken from it.",
}


# ------------------------------------------------------------------ helpers
def cuttings(**overrides: Any) -> Session:
    """0 taken, 3 new batches of 10 plants."""
    return a_session(**({"taken": 0, "children": 3, "per_child": 10} | overrides))


def cut_of(batch: int) -> Event:
    return Event.objects.get(batch_id=batch, action="subculture")


def logged(by: User, batch: int, action: str, qty: int, when: datetime) -> int:
    reason = {"loss": "loss_rot", "out": "out_given_away"}.get(action)
    entry = LogEntry(action, qty, reason_code=reason, occurred_at=when)
    return log_entry(uuid.uuid4(), by, batch, entry).event_ids[0]


# ----------------------------------------------------------- the words (§6)
@pytest.mark.parametrize(("rule", "words"), NEW_WORDS.items())
def test_s6_each_new_rule_has_its_words(rule: str, words: str) -> None:
    assert MESSAGES.get(rule) == words


# ------------------------------------------------------- it saves (AC1, F1)
def test_ac1_the_parent_keeps_its_units_and_each_new_batch_has_its_own(
    tech: User, parent: int
) -> None:
    run_session(tech, parent, cuttings())

    assert live_count(parent) == 12
    cut = cut_of(parent)
    assert (cut.qty_in, cut.qty_out, cut.media_code_id) == (0, 0, "M001")
    assert [child.live_count for child in children_of(parent)] == [10, 10, 10]


def test_ac1_the_parent_keeps_its_own_stage_and_stays_open(
    tech: User, parent: int
) -> None:
    run_session(tech, parent, cuttings())

    batch = Batch.objects.get(pk=parent)
    assert (batch.stage_id, batch.status) == ("P2", "open")


# ------------------------------------------------------ numbers (AC2, AC3, F10)
@pytest.mark.parametrize(
    "contaminated",
    [
        {"thrown": 1, "thrown_reason": FUNGAL},
        {"kept": 1},
        {"thrown": 1, "thrown_reason": FUNGAL, "kept": 1},
    ],
    ids=["thrown", "kept", "both"],
)
def test_ac2_none_taken_so_none_can_be_contaminated(
    tech: User, parent: int, contaminated: dict[str, Any]
) -> None:
    refused_session(tech, parent, cuttings(**contaminated), NONE_TAKEN)


def test_ac3_units_taken_and_all_contaminated_is_refused_as_before(
    tech: User, parent: int
) -> None:
    refused_session(tech, parent, cuttings(taken=2, kept=2), "subculture_none_used")


@pytest.mark.parametrize(
    ("overrides", "words"),
    [
        ({"taken": -1}, "Enter a whole number, 0 or more."),
        ({"per_child": 0}, "Enter a whole number, 1 or more."),
    ],
    ids=["taken-below-0", "f10-no-empty-new-batch"],
)
def test_ac4_f10_the_range_words_name_the_least_allowed(
    tech: User, parent: int, overrides: dict[str, int], words: str
) -> None:
    before = everything()

    with pytest.raises(Refused) as caught:
        run_session(tech, parent, cuttings(**overrides))

    assert (caught.value.rule, caught.value.message) == ("log_qty_range", words)
    assert everything() == before


# ------------------------------------------- the batch must hold something (F3)
def emptied_now(tech: User, plant: int) -> tuple[int, Session]:
    batch = started(tech, plant, occurred_at=days_ago(3, 9))
    logged(tech, batch, "out", 12, days_ago(1, 9))
    return batch, cuttings()


def empty_that_day(tech: User, plant: int) -> tuple[int, Session]:
    batch = started(tech, plant, occurred_at=days_ago(6, 9))
    logged(tech, batch, "out", 12, days_ago(5, 9))
    logged(tech, batch, "count", 12, days_ago(3, 9))
    return batch, cuttings(occurred_at=days_ago(4, 9))


def not_started(tech: User, plant: int) -> tuple[int, Session]:
    batch = started(tech, plant, occurred_at=days_ago(2, 9))
    return batch, cuttings(occurred_at=days_ago(4, 9))


@pytest.mark.parametrize("build", [emptied_now, empty_that_day, not_started])
def test_f3_cuttings_from_a_batch_holding_nothing_are_refused(
    tech: User, plant: int, build: Callable[[User, int], tuple[int, Session]]
) -> None:
    batch, session = build(tech, plant)

    refused_session(tech, batch, session, NOTHING)
    with refused(NOTHING):  # the check step says the same
        preview_subculture(tech, uuid.uuid4(), batch, session)


def test_f3_backdated_to_when_the_batch_held_units_is_allowed(
    tech: User, plant: int
) -> None:
    batch, _ = emptied_now(tech, plant)

    run_session(tech, batch, cuttings(occurred_at=days_ago(2, 9)))

    assert live_count(batch) == 0
    assert len(children_of(batch)) == 3


@pytest.fixture
def cut_batch(tech: User, plant: int) -> tuple[int, int, int]:
    """12 vessels 6 days ago, all out 5 days ago, a Count of 12 found 4 days
    ago, cuttings 2 days ago: (batch, the Count, the cut)."""
    batch = started(tech, plant, occurred_at=days_ago(6, 9))
    logged(tech, batch, "out", 12, days_ago(5, 9))
    counted = logged(tech, batch, "count", 12, days_ago(4, 9))
    run_session(tech, batch, cuttings(occurred_at=days_ago(2, 9)))
    return batch, counted, cut_of(batch).pk


def refused_naming(cut: int, write: Callable[[], object]) -> None:
    """Refused, naming the cut that would come from nothing; nothing written."""
    before = everything()
    with pytest.raises(Refused) as caught:
        write()
    assert (caught.value.rule, list(caught.value.event_ids)) == (NOTHING, [cut])
    assert everything() == before


@pytest.mark.parametrize(("action", "qty"), [("loss", 12), ("count", 0)])
def test_f3_a_backdated_entry_can_t_empty_the_batch_before_the_cut(
    tech: User, cut_batch: tuple[int, int, int], action: str, qty: int
) -> None:
    batch, _, cut = cut_batch

    refused_naming(cut, lambda: logged(tech, batch, action, qty, days_ago(3, 9)))


@pytest.mark.parametrize("when", [(5, 12), (7, 9)], ids=["empty", "not-started"])
def test_f3_the_cut_s_date_can_t_move_to_when_the_batch_held_nothing(
    supervisor: User, cut_batch: tuple[int, int, int], when: tuple[int, int]
) -> None:
    _, _, cut = cut_batch
    moved = days_ago(*when)

    refused_naming(
        cut, lambda: correct(supervisor, cut, DATE_REASON, occurred_at=moved)
    )


def test_f3_a_void_can_t_take_away_the_units_it_was_cut_from(
    supervisor: User, cut_batch: tuple[int, int, int]
) -> None:
    _, counted, cut = cut_batch

    refused_naming(cut, lambda: void(supervisor, counted, VOID_REASON))


def test_f3_emptying_the_batch_after_the_cut_is_allowed(
    tech: User, cut_batch: tuple[int, int, int]
) -> None:
    batch, _, _ = cut_batch

    logged(tech, batch, "loss", 12, days_ago(1, 9))

    assert live_count(batch) == 0


def test_f3_the_count_sheet_refuses_under_the_batch_s_row(
    tech: User, user: int
) -> None:
    collection = plant_in("collection", user, sku="PHL007")
    batch = started(tech, collection, occurred_at=days_ago(5, 9))
    run_session(tech, batch, cuttings(occurred_at=days_ago(2, 9)))
    before = everything()

    with pytest.raises(Refused) as caught:
        count_sheet(
            uuid.uuid4(), tech, CountSheet({batch: 0}, occurred_at=days_ago(3, 9))
        )

    assert caught.value.rule == NOTHING
    assert getattr(caught.value, "field", None) == f"count-{batch}"
    assert NEW_WORDS[NOTHING] in caught.value.message
    assert everything() == before


# ------------------------------------------------- the rule itself, on values
START = datetime(2026, 11, 1, 9, 0, tzinfo=UTC)


def event(id_: int, action: str, day: int, **values: Any) -> Effective:
    return Effective(id_, action, START + timedelta(days=day), **values)


INTAKE = event(1, "intake", 0, qty_in=1)
OUT = event(2, "out", 1, qty_out=1)


@pytest.mark.parametrize(
    ("events", "found"),
    [
        ([INTAKE, event(3, "subculture", 1)], None),  # 1 unit is enough
        ([INTAKE, OUT, event(3, "subculture", 2)], 3),
        ([INTAKE, OUT, event(3, "subculture", 2), event(4, "subculture", 3)], 3),
        ([event(3, "subculture", 0), event(4, "intake", 1, qty_in=5)], 3),
        ([event(3, "subculture", 2), OUT, INTAKE], 3),  # dated order, not given
        ([INTAKE, event(3, "subculture", 1, qty_out=1)], None),  # units taken
        ([INTAKE, OUT, event(3, "stage_change", 2, stage_to="P1")], None),
    ],
    ids=["held", "empty", "first-of-two", "before-start", "order", "taken", "other"],
)
def test_f3_first_empty_cut_names_the_first_cut_from_nothing(
    events: list[Effective], found: int | None
) -> None:
    first = first_empty_cut(events)

    assert (None if first is None else first.id) == found


# -------------------------------------------------------------- Void (AC8)
def test_ac8_a_void_takes_the_new_batches_back_and_leaves_the_parent(
    tech: User, supervisor: User, parent: int
) -> None:
    run_session(tech, parent, cuttings())

    void(supervisor, cut_of(parent).pk, VOID_REASON)

    assert {child.status for child in children_of(parent)} == {"voided"}
    assert {child.live_count for child in children_of(parent)} == {0}
    assert live_count(parent) == 12


# ----------------------------------------------------------- Correct (AC9)
def test_ac9_the_quantity_can_t_be_corrected(
    tech: User, supervisor: User, parent: int
) -> None:
    run_session(tech, parent, cuttings())
    before = everything()

    with refused("event_correction_keeps_shape"):
        correct(supervisor, cut_of(parent).pk, QTY_REASON, qty_out=5)

    assert everything() == before


def test_ac9_an_ordinary_session_can_t_become_cuttings(
    tech: User, supervisor: User, parent: int
) -> None:
    """Passes before G3 too: the rule is there already."""
    run_session(tech, parent, a_session())

    with refused("event_correction_keeps_shape"):
        correct(supervisor, cut_of(parent).pk, QTY_REASON, qty_out=0)


def test_ac9_the_date_can_be_corrected(
    tech: User, supervisor: User, plant: int
) -> None:
    batch = started(tech, plant, occurred_at=days_ago(5, 9))
    run_session(tech, batch, cuttings(occurred_at=days_ago(2, 9)))
    cut = cut_of(batch).pk

    correct(supervisor, cut, DATE_REASON, occurred_at=days_ago(3, 9))

    [now] = [e for e in Event.objects.effective_events(batch) if e.id == cut]
    assert (now.occurred_at, now.qty_out) == (days_ago(3, 9), 0)
    assert live_count(batch) == 12


# ------------------------------------------------------------ resend (AC12)
def test_ac12_a_double_tap_saves_once(tech: User, parent: int) -> None:
    operation = run_session(tech, parent, cuttings())
    before = everything()

    again = subculture_session(operation, tech, parent, cuttings())

    assert again.already_saved
    assert everything() == before
    assert session_batches(operation).count() == 3
