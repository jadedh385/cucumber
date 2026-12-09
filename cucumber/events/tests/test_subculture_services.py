"""U1.5 AC1–AC12, AC18–AC20, design §4, §6, §9: the subculture session,
Quarantine and Release services.

A session is up to three operations (subculture, Contamination, Quarantine)
in one transaction under one resend guard (F1). The parent is PHL004 · B001
from `started`: 12 vessels in Magenta boxes, Lab at P2, 5 a vessel.

Contracts fixed here (where §4 left them open): `Session` as in §4.1; the
check order of §4.1 (the first refusal wins); `session_ids` gives the form's
id, then `uuid5(id, "contamination")`, then `uuid5(id, "quarantine")`.

Red until G3: `events/subculture.py` is stubs and the new words don't exist.
"""

import uuid
from dataclasses import replace
from io import StringIO
from typing import Any

import pytest
from django.contrib.auth.models import User

from cucumber.accounts.permissions import Permission, row_of
from cucumber.batches.models import Batch
from cucumber.batches.tests.conftest import counted_as, started
from cucumber.core.refusals import MESSAGES, Refused
from cucumber.core.tests.stock import (
    days_ago,
    intake_into_new_batch,
    live_count,
    log,
    not_allowed,
    refused,
)
from cucumber.events import services
from cucumber.events.models import Action, Event, Operation
from cucumber.events.services import (
    NewBatch,
    NewEvent,
    close,
    save_operation,
    void,
)
from cucumber.events.subculture import (
    MOST_CHILDREN,
    Session,
    quarantine,
    release,
    session_batches,
    session_ids,
    subculture_session,
)
from cucumber.events.tests.test_log_entry import switch_off
from cucumber.references.lists import ListName
from cucumber.references.tests.support import switched_off

pytestmark = pytest.mark.django_db

VOID_REASON = "void_wrong_batch"
FUNGAL = "contamination_fungal"  # seeded (references 0012)

NEW_WORDS = {
    "subculture_lab_only": "Only a batch in the Lab can be subcultured.",
    "batch_quarantined": "This batch is in quarantine. Release it first.",
    "subculture_children_range": "Make 1 to 20 new batches.",
    "subculture_none_used": (
        "Every unit taken is contaminated, so none are left to subculture."
        " Log a Contamination or Quarantine instead."
    ),
    "subculture_needs_medium": "Choose a medium.",
    "subculture_child_unit": "New batches count plants or vessels.",
    "subculture_child_not_seed": (
        "New batches can't start at S0. Choose the stage they go into."
    ),
    "release_not_quarantined": "This batch isn't in quarantine.",
    "quarantine_already": "This batch is already in quarantine.",
}


# ------------------------------------------------------------------ helpers
def a_session(**overrides: Any) -> Session:
    """6 vessels taken, 5 new batches of 3 plants in Jars, M001, P1."""
    values: dict[str, Any] = {
        "taken": 6,
        "children": 5,
        "per_child": 3,
        "count_unit": "plant",
        "container_type_code": "jar",
        "media_code": "M001",
        "stage_code": "P1",
        **overrides,
    }
    return Session(**values)


def contaminated(**overrides: Any) -> Session:
    """AC7's example: 6 taken, 4 used, 1 thrown away (Fungal), 1 kept."""
    return a_session(thrown=1, thrown_reason=FUNGAL, kept=1, **overrides)


def run_session(
    by: User, batch: int, session: Session, operation_id: uuid.UUID | None = None
) -> uuid.UUID:
    """Save `session` on `batch`; its operation id."""
    operation_id = operation_id or uuid.uuid4()
    subculture_session(operation_id, by, batch, session)
    return operation_id


def everything() -> tuple[int, int, int, int]:
    """Operations, events, batches and every live count: unchanged = nothing saved."""
    return (
        Operation.objects.count(),
        Event.objects.count(),
        Batch.objects.count(),
        sum(Batch.objects.values_list("live_count", flat=True)),
    )


def children_of(parent: int, origin: str = "subculture") -> list[Batch]:
    return list(
        Batch.objects.filter(parent_batch_id=parent, origin=origin).order_by("id")
    )


def refused_session(by: User, batch: int, session: Session, rule: str) -> None:
    """The session is refused by `rule` and nothing at all is written."""
    before = everything()
    with refused(rule):
        run_session(by, batch, session)
    assert everything() == before


def quarantined(by: User, parent_id: int, qty: int = 1) -> int:
    """A quarantined child of `parent_id`, through `save_operation` (U0.2b)."""
    parent = Batch.objects.get(pk=parent_id)
    child = NewBatch(
        plant_id=parent.plant_id,
        origin="quarantine",
        location_code=parent.location_id,
        count_unit=parent.count_unit,
        container_type_code=parent.container_type_id,
        plants_per_vessel=parent.plants_per_vessel,
        parent_batch_id=parent_id,
    )
    entries = [
        NewEvent("quarantine", batch_id=parent_id, qty_out=qty),
        NewEvent("intake", new_batch=child, qty_in=qty, stage_to=parent.stage_id),
    ]
    [made] = save_operation(uuid.uuid4(), by, entries, picked=False).batch_ids
    return made


@pytest.fixture
def parent(tech: User, plant: int) -> int:
    return started(tech, plant)


@pytest.fixture
def seed_lot(tech: User, plant: int) -> int:
    """A Lab seed lot: 400 mg at S0 (AC19)."""
    return started(
        tech,
        plant,
        stage_code="S0",
        count_unit="mg",
        plants_per_vessel=None,
        qty=400,
    )


# ------------------------------------------------------------ the words (§6)
@pytest.mark.parametrize(("rule", "words"), NEW_WORDS.items())
def test_s6_each_new_rule_has_its_words(rule: str, words: str) -> None:
    assert MESSAGES[rule] == words


def test_s6_most_children_is_20() -> None:
    assert MOST_CHILDREN == 20


# ------------------------------------------------------------ a session (AC1)
def test_ac1_the_parent_loses_the_units_used(tech: User, parent: int) -> None:
    run_session(tech, parent, a_session())

    assert live_count(parent) == 6
    [used] = Event.objects.filter(batch_id=parent, action="subculture")
    assert (used.qty_out, used.media_code_id) == (6, "M001")


def test_ac1_each_child_is_made_from_the_parent(
    tech: User, parent: int, plant: int
) -> None:
    run_session(tech, parent, a_session())

    children = children_of(parent)
    assert len(children) == 5
    for child in children:
        assert (child.plant_id, child.location_id, child.stage_id) == (
            plant,
            "lab",
            "P1",
        )
        assert (child.live_count, child.status, child.quarantined) == (3, "open", False)
        assert counted_as(child.pk) == ("plant", "jar", None)


def test_ac1_each_child_s_intake_has_the_medium_and_stage(
    tech: User, parent: int
) -> None:
    run_session(tech, parent, a_session())

    intakes = Event.objects.filter(
        batch__parent_batch_id=parent, action="intake"
    ).values_list("qty_in", "media_code_id", "stage_to_id")
    assert list(intakes) == [(3, "M001", "P1")] * 5


def test_ac1_the_subculture_and_children_are_one_operation(
    tech: User, parent: int
) -> None:
    operation = run_session(tech, parent, a_session())

    events = Event.objects.filter(operation_id=operation)
    assert events.count() == 6
    assert {b.created_operation_id for b in children_of(parent)} == {operation}
    assert Operation.objects.filter(pk=operation).exists()


def test_ac1_the_note_goes_on_every_event_of_the_session(
    tech: User, parent: int
) -> None:
    """F9: one note, every event of all three operations."""
    operation = run_session(tech, parent, contaminated(note="jar 4 cracked"))

    notes = Event.objects.filter(operation_id__in=session_ids(operation))
    assert set(notes.values_list("note", flat=True)) == {"jar 4 cracked"}


@pytest.mark.parametrize("note", ["V2 PHL001 Kim", "  V2 PHL001 Kim"])
def test_a_note_cannot_start_like_an_imported_intake(
    tech: User, parent: int, note: str
) -> None:
    """Metrics reads an Intake note starting "V2 " as imported (U5.1a F4)."""
    refused_session(tech, parent, contaminated(note=note), "note_reserved_start")


def test_a_note_that_only_looks_like_the_key_is_saved(tech: User, parent: int) -> None:
    operation = run_session(tech, parent, contaminated(note="v2 shelf"))

    intakes = Event.objects.filter(
        operation_id__in=session_ids(operation), action=Action.INTAKE
    )
    assert set(intakes.values_list("note", flat=True)) == {"v2 shelf"}


# ------------------------------------------------------------- numbers (AC2)
@pytest.mark.parametrize(
    ("overrides", "rule"),
    [
        ({"children": 0}, "subculture_children_range"),
        ({"children": 21}, "subculture_children_range"),
        ({"per_child": 0}, "log_qty_range"),
        ({"taken": 0}, "log_qty_range"),
        ({"thrown": -1, "thrown_reason": FUNGAL}, "log_qty_range"),
        ({"kept": -1}, "log_qty_range"),
        ({"taken": 2, "thrown": 1, "thrown_reason": FUNGAL, "kept": 1},
         "subculture_none_used"),
        ({"taken": 2, "kept": 3}, "subculture_none_used"),
    ],
)  # fmt: skip
def test_ac2_bad_numbers_are_refused_and_nothing_is_saved(
    tech: User, parent: int, overrides: dict[str, Any], rule: str
) -> None:
    refused_session(tech, parent, a_session(**overrides), rule)


def test_ac2_twenty_children_save(tech: User, plant: int) -> None:
    parent = started(tech, plant, qty=40)

    run_session(tech, parent, a_session(taken=20, children=20))

    assert len(children_of(parent)) == 20


# --------------------------------------------------- the parent's count (AC3)
def test_ac3_taking_more_than_the_parent_holds_says_only_n_left(
    tech: User, parent: int
) -> None:
    before = everything()

    with pytest.raises(Refused) as caught:
        run_session(tech, parent, a_session(taken=13))

    assert caught.value.rule == "log_more_than_left"
    assert caught.value.message == "Only 12 vessels left."
    assert everything() == before


def test_ac3_contaminated_units_count_towards_units_taken(
    tech: User, parent: int
) -> None:
    """Q3a b: 12 taken (10 used, 1 thrown away, 1 kept) fits; 13 doesn't."""
    run_session(tech, parent, contaminated(taken=12))

    assert live_count(parent) == 0


def test_f2_a_backdated_session_must_fit_the_count_at_its_date(
    tech: User, plant: int
) -> None:
    """Review S2: 15 fits today's 20, not the 10 held two days ago."""
    parent = intake_into_new_batch(
        tech, plant, 10, location="lab", stage="P2", occurred_at=days_ago(3, 9)
    )
    log(tech, parent, "count", counted_qty=20, occurred_at=days_ago(1, 9))
    before = everything()

    with pytest.raises(Refused) as caught:
        run_session(tech, parent, a_session(taken=15, occurred_at=days_ago(2, 9)))

    assert caught.value.rule == "log_more_than_left"
    assert caught.value.message == "Only 10 plants left."
    assert everything() == before


# --------------------------------------------------------- the parent (AC4)
def test_ac4_a_closed_parent_is_refused(tech: User, parent: int) -> None:
    log(tech, parent, "out", qty_out=12)
    close(uuid.uuid4(), tech, parent)

    refused_session(tech, parent, a_session(), "batch_not_open")


def test_ac4_a_voided_parent_is_refused(
    tech: User, supervisor: User, parent: int
) -> None:
    intake = Event.objects.get(batch_id=parent, action="intake").pk
    void(supervisor, intake, VOID_REASON)

    refused_session(tech, parent, a_session(), "batch_not_open")


def test_ac4_a_nursery_parent_is_refused(tech: User, plant: int) -> None:
    nursery = intake_into_new_batch(tech, plant, 12)

    refused_session(tech, nursery, a_session(), "subculture_lab_only")


def test_f6_a_quarantined_parent_is_refused(tech: User, parent: int) -> None:
    """Q3 a: "Release it first." The kept child is itself in the Lab."""
    run_session(tech, parent, contaminated())
    [held] = children_of(parent, "quarantine")

    refused_session(tech, held.pk, a_session(taken=1, children=1), "batch_quarantined")


# -------------------------------------------------- medium and stage (AC5)
@pytest.mark.parametrize(
    ("overrides", "rule"),
    [
        ({"media_code": None}, "subculture_needs_medium"),
        ({"stage_code": None}, "batch_lab_needs_stage"),
    ],
)
def test_ac5_a_missing_medium_or_stage_is_refused(
    tech: User, parent: int, overrides: dict[str, Any], rule: str
) -> None:
    refused_session(tech, parent, a_session(**overrides), rule)


@pytest.mark.parametrize(
    ("name", "overrides"),
    [
        (ListName.MEDIA_CODES, {"media_code": "M002"}),
        (ListName.STAGES, {"stage_code": "P1"}),
        (ListName.CONTAINER_TYPES, {"container_type_code": "jar"}),
    ],
)
def test_ac5_a_switched_off_pick_is_refused(
    tech: User, parent: int, name: ListName, overrides: dict[str, Any]
) -> None:
    switched_off(name, next(iter(overrides.values())))

    refused_session(tech, parent, a_session(**overrides), "list_item_inactive")


# ------------------------------------------- the children's unit (AC6, AC19)
def test_ac6_a_seed_lot_in_mg_makes_children_in_vessels(
    tech: User, seed_lot: int
) -> None:
    run_session(
        tech, seed_lot, a_session(taken=100, count_unit="vessel", stage_code="P0")
    )

    assert {counted_as(c.pk)[0] for c in children_of(seed_lot)} == {"vessel"}
    lot = Batch.objects.get(pk=seed_lot)
    assert (lot.count_unit, lot.stage_id, lot.live_count) == ("mg", "S0", 300)


@pytest.mark.parametrize("unit", ["mg", "seed"])
def test_ac6_children_in_mg_or_seed_are_refused(
    tech: User, parent: int, unit: str
) -> None:
    refused_session(tech, parent, a_session(count_unit=unit), "subculture_child_unit")


def test_ac19_children_at_s0_are_refused(tech: User, seed_lot: int) -> None:
    refused_session(
        tech,
        seed_lot,
        a_session(taken=100, stage_code="S0"),
        "subculture_child_not_seed",
    )


def test_seed_lot_kept_units_go_to_a_quarantined_seed_lot(
    tech: User, seed_lot: int
) -> None:
    """§9: the quarantine child is S0 in mg; the seed-lot rules accept it."""
    run_session(tech, seed_lot, a_session(taken=100, kept=10, count_unit="vessel"))

    [held] = children_of(seed_lot, "quarantine")
    assert (held.stage_id, held.count_unit, held.live_count) == ("S0", "mg", 10)
    assert live_count(seed_lot) == 300


# --------------------------------------- contamination at a session (AC7–AC9)
def test_ac7_the_parent_loses_every_unit_taken(tech: User, parent: int) -> None:
    run_session(tech, parent, contaminated())

    assert live_count(parent) == 6
    by_action = dict(
        Event.objects.filter(batch_id=parent)
        .exclude(action="intake")
        .values_list("action", "qty_out")
    )
    assert by_action == {"subculture": 4, "contamination": 1, "quarantine": 1}


def test_ac8_the_thrown_away_units_are_a_contamination_with_its_reason(
    tech: User, parent: int
) -> None:
    run_session(tech, parent, contaminated())

    [thrown] = Event.objects.filter(batch_id=parent, action="contamination")
    assert (thrown.qty_out, thrown.reason_id) == (1, FUNGAL)


@pytest.mark.parametrize("reason", [None, "out_given_away"])
def test_ac8_thrown_away_needs_a_contamination_reason(
    tech: User, parent: int, reason: str | None
) -> None:
    rule = "reason_required" if reason is None else "reason_wrong_list"

    refused_session(tech, parent, a_session(thrown=1, thrown_reason=reason), rule)


def test_ac8_a_switched_off_reason_is_refused(tech: User, parent: int) -> None:
    """Review S3: `require_reason` checks `active`, as the log page."""
    switch_off("reasons", FUNGAL)

    refused_session(tech, parent, contaminated(), "reason_wrong_list")


def test_ac9_the_kept_units_make_one_quarantined_child(tech: User, parent: int) -> None:
    run_session(tech, parent, contaminated())

    [held] = children_of(parent, "quarantine")
    assert (held.live_count, held.quarantined, held.status) == (1, True, "open")
    assert (held.location_id, held.stage_id) == ("lab", "P2")
    assert counted_as(held.pk) == ("vessel", "magenta_box", 5)
    [moved] = Event.objects.filter(batch_id=parent, action="quarantine")
    assert moved.qty_out == 1


def test_ac9_nothing_contaminated_writes_one_operation(tech: User, parent: int) -> None:
    operation = run_session(tech, parent, a_session())

    assert set(
        Event.objects.filter(batch_id=parent).values_list("operation_id", flat=True)
    ) == {
        Event.objects.get(batch_id=parent, action="intake").operation_id,
        operation,
    }
    assert not Operation.objects.filter(pk__in=session_ids(operation)[1:]).exists()
    assert not Event.objects.filter(action__in=["contamination", "quarantine"]).exists()


# ------------------------------------------------ three operations (AC10)
def test_ac10_the_session_ids_come_from_the_form_s_id() -> None:
    operation = uuid.uuid4()

    assert session_ids(operation) == (
        operation,
        uuid.uuid5(operation, "contamination"),
        uuid.uuid5(operation, "quarantine"),
    )


def test_ac10_each_part_is_its_own_operation(tech: User, parent: int) -> None:
    operation = run_session(tech, parent, contaminated())
    sub, thrown, kept = session_ids(operation)

    actions = {
        op: set(Event.objects.filter(operation_id=op).values_list("action", flat=True))
        for op in (sub, thrown, kept)
    }
    assert actions == {
        sub: {"subculture", "intake"},
        thrown: {"contamination"},
        kept: {"quarantine", "intake"},
    }


def make_batch_failing(monkeypatch: pytest.MonkeyPatch, fails: Any) -> None:
    """`make_batch` raises when `fails(call number, new batch)` is true."""
    real = services.make_batch
    calls = []

    def failing(*args: Any) -> Batch:
        calls.append(args)
        if fails(len(calls), args[2]):
            raise RuntimeError("forced in a test")
        return real(*args)

    monkeypatch.setattr(services, "make_batch", failing)


@pytest.mark.parametrize(
    "fails",
    [
        lambda n, new: n == 3,  # the third child of the subculture
        lambda n, new: new.origin == "quarantine",  # in the Quarantine
    ],
    ids=["third-child", "quarantine"],
)
def test_ac20_a_failure_part_way_saves_nothing(
    tech: User, parent: int, monkeypatch: pytest.MonkeyPatch, fails: Any
) -> None:
    make_batch_failing(monkeypatch, fails)
    before = everything()

    with pytest.raises(RuntimeError, match="forced in a test"):
        run_session(tech, parent, contaminated())

    assert everything() == before
    assert live_count(parent) == 12


# --------------------------------------------------------- resend (AC11, F8)
def test_ac11_a_double_tap_saves_once(tech: User, parent: int) -> None:
    operation = run_session(tech, parent, contaminated())
    before = everything()

    again = subculture_session(operation, tech, parent, contaminated())

    assert again.already_saved
    assert everything() == before
    assert live_count(parent) == 6


def test_ac11_a_resend_that_no_longer_fits_is_still_already_saved(
    tech: User, parent: int
) -> None:
    """The guard comes first: the parent's 0 left can't refuse the resend."""
    operation = run_session(tech, parent, contaminated(taken=12))

    again = subculture_session(operation, tech, parent, contaminated(taken=12))

    assert again.already_saved


def test_ac11_a_resend_after_a_void_is_still_already_saved(
    tech: User, supervisor: User, parent: int
) -> None:
    operation = run_session(tech, parent, a_session())
    used = Event.objects.get(batch_id=parent, action="subculture").pk
    void(supervisor, used, VOID_REASON)

    again = subculture_session(operation, tech, parent, a_session())

    assert again.already_saved
    assert live_count(parent) == 12


def test_ac11_someone_else_resending_is_refused(
    tech: User, other_tech: User, parent: int
) -> None:
    operation = run_session(tech, parent, a_session())

    with refused("operation_saved_by_other"):
        subculture_session(operation, other_tech, parent, a_session())


def test_f8_the_session_s_batches_are_the_same_after_a_resend(
    tech: User, parent: int
) -> None:
    operation = run_session(tech, parent, contaminated())
    first = set(session_batches(operation).values_list("id", flat=True))

    subculture_session(operation, tech, parent, contaminated())

    assert first == set(session_batches(operation).values_list("id", flat=True))
    assert first == set(
        Batch.objects.filter(parent_batch_id=parent).values_list("id", flat=True)
    )
    assert len(first) == 6


# -------------------------------------------------------------- Void (AC12)
def test_ac12_voiding_the_subculture_voids_every_child(
    tech: User, supervisor: User, parent: int
) -> None:
    run_session(tech, parent, contaminated())
    used = Event.objects.get(batch_id=parent, action="subculture").pk

    void(supervisor, used, VOID_REASON)

    assert {c.status for c in children_of(parent)} == {"voided"}
    assert live_count(parent) == 10  # 4 back; the Contamination and Quarantine stay
    [held] = children_of(parent, "quarantine")
    assert (held.status, held.live_count) == ("open", 1)
    kept = Event.objects.filter(
        batch_id=parent, action__in=["contamination", "quarantine"]
    )
    assert not kept.filter(voided_by__isnull=False).exists()


def test_ac12_a_child_with_later_entries_blocks_the_void(
    tech: User, supervisor: User, parent: int
) -> None:
    run_session(tech, parent, a_session())
    log(tech, children_of(parent)[0].pk, "count", counted_qty=2)
    used = Event.objects.get(batch_id=parent, action="subculture").pk

    with refused("void_has_later_events"):
        void(supervisor, used, VOID_REASON)


def test_n2_a_parent_closed_after_the_session_blocks_the_void_until_the_close_is(
    tech: User, supervisor: User, parent: int
) -> None:
    run_session(tech, parent, a_session(taken=12))
    close(uuid.uuid4(), tech, parent)
    used = Event.objects.get(batch_id=parent, action="subculture").pk

    with refused("batch_not_open"):
        void(supervisor, used, VOID_REASON)

    void(supervisor, Event.objects.get(batch_id=parent, action="close").pk, VOID_REASON)
    void(supervisor, used, VOID_REASON)
    assert live_count(parent) == 12


# ---------------------------------------------------------- Done by (AC15)
def test_ac15_done_by_goes_on_every_event_of_the_session(
    supervisor: User, tech: User, parent: int
) -> None:
    operation = uuid.uuid4()
    subculture_session(operation, supervisor, parent, contaminated(staff_id=tech.pk))

    events = Event.objects.filter(operation_id__in=session_ids(operation))
    assert events.count() == 9  # 1 + 5, 1, 1 + 1
    assert {(e.staff_id, e.recorded_by_id) for e in events} == {
        (tech.pk, supervisor.pk)
    }


def test_ac15_a_tech_can_t_save_a_session_done_by_someone_else(
    tech: User, other_tech: User, parent: int
) -> None:
    with refused("staff_must_be_you"):
        run_session(tech, parent, a_session(staff_id=other_tech.pk))
    assert live_count(parent) == 12


# ------------------------------------------------------------- roles (AC16)
@pytest.mark.parametrize("person", ["read_only", "no_role"])
def test_ac16_read_only_and_no_role_may_not_subculture(
    person: str, parent: int, request: pytest.FixtureRequest
) -> None:
    who = request.getfixturevalue(person)
    before = everything()

    with not_allowed():
        run_session(who, parent, a_session())
    assert everything() == before


@pytest.mark.parametrize("person", ["tech", "supervisor", "admin"])
def test_ac16_every_worker_may_subculture(
    person: str, parent: int, request: pytest.FixtureRequest
) -> None:
    run_session(request.getfixturevalue(person), parent, contaminated())

    assert live_count(parent) == 6


def test_roles_log_work_and_split_close_loss_hold_the_same_roles() -> None:
    """A session with kept units writes a Quarantine (§7, §9 Roles)."""
    assert (
        row_of(Permission.LOG_WORK).allowed
        == row_of(Permission.SPLIT_CLOSE_LOSS).allowed
    )


# --------------------------------------------------- standalone Quarantine (Q6)
def test_q6_a_quarantine_moves_units_into_a_quarantined_child(
    tech: User, parent: int
) -> None:
    saved = quarantine(uuid.uuid4(), tech, parent, 2, note="white spots")

    [held] = Batch.objects.filter(pk__in=saved.batch_ids)
    assert (held.origin, held.quarantined, held.parent_batch_id) == (
        "quarantine",
        True,
        parent,
    )
    assert (held.live_count, held.location_id, held.stage_id) == (2, "lab", "P2")
    assert counted_as(held.pk) == ("vessel", "magenta_box", 5)
    assert live_count(parent) == 10
    assert set(
        Event.objects.filter(operation_id=saved.operation_id).values_list(
            "note", flat=True
        )
    ) == {"white spots"}


def test_q4_a_nursery_batch_may_be_quarantined(tech: User, plant: int) -> None:
    nursery = intake_into_new_batch(tech, plant, 12)

    quarantine(uuid.uuid4(), tech, nursery, 3)

    assert live_count(nursery) == 9


@pytest.mark.parametrize(
    ("qty", "rule", "words"),
    [
        (0, "log_qty_range", "Enter a whole number, 1 or more."),
        (13, "log_more_than_left", "Only 12 vessels left."),
    ],
)
def test_q6_a_bad_quarantine_quantity_is_refused(
    tech: User, parent: int, qty: int, rule: str, words: str
) -> None:
    before = everything()

    with pytest.raises(Refused) as caught:
        quarantine(uuid.uuid4(), tech, parent, qty)

    assert (caught.value.rule, caught.value.message) == (rule, words)
    assert everything() == before


def test_g4_a_quarantined_batch_can_t_be_quarantined_again(
    tech: User, parent: int
) -> None:
    """G4 (Owner): refuse it; release first. Nothing is written."""
    held = quarantined(tech, parent, 2)
    before = everything()

    with refused("quarantine_already"):
        quarantine(uuid.uuid4(), tech, held, 1)

    assert everything() == before


def test_q6_a_closed_batch_can_t_be_quarantined(tech: User, parent: int) -> None:
    log(tech, parent, "out", qty_out=12)
    close(uuid.uuid4(), tech, parent)

    with refused("batch_not_open"):
        quarantine(uuid.uuid4(), tech, parent, 1)


def test_q6_a_quarantine_resent_saves_once(tech: User, parent: int) -> None:
    operation = uuid.uuid4()
    quarantine(operation, tech, parent, 2)

    again = quarantine(operation, tech, parent, 2)

    assert again.already_saved
    assert live_count(parent) == 10


@pytest.mark.parametrize("person", ["read_only", "no_role"])
def test_q6_read_only_and_no_role_may_not_quarantine(
    person: str, parent: int, request: pytest.FixtureRequest
) -> None:
    with not_allowed():
        quarantine(uuid.uuid4(), request.getfixturevalue(person), parent, 1)


# --------------------------------------------------------------- Release (AC18)
@pytest.fixture
def held(tech: User, parent: int) -> int:
    """A quarantined child of 2 vessels, so Release is red only for itself."""
    return quarantined(tech, parent, 2)


def test_ac18_a_release_clears_the_flag_and_keeps_the_count(
    tech: User, held: int
) -> None:
    saved = release(uuid.uuid4(), tech, held, note="clean after 7 days")

    batch = Batch.objects.get(pk=held)
    assert (batch.quarantined, batch.live_count, batch.status) == (False, 2, "open")
    [event] = Event.objects.filter(operation_id=saved.operation_id)
    assert (event.action, event.qty_in, event.qty_out) == ("release", 0, 0)
    assert event.note == "clean after 7 days"


def test_ac18_a_batch_not_in_quarantine_can_t_be_released(
    tech: User, parent: int
) -> None:
    before = everything()

    with refused("release_not_quarantined"):
        release(uuid.uuid4(), tech, parent)
    assert everything() == before


def test_ac18_a_second_release_is_refused(tech: User, held: int) -> None:
    release(uuid.uuid4(), tech, held)

    with refused("release_not_quarantined"):
        release(uuid.uuid4(), tech, held)


def test_ac18_a_release_resent_saves_once(tech: User, held: int) -> None:
    operation = uuid.uuid4()
    release(operation, tech, held)

    assert release(operation, tech, held).already_saved


def test_ac18_a_closed_quarantined_batch_can_t_be_released(
    tech: User, held: int
) -> None:
    log(tech, held, "contamination", qty_out=2)
    close(uuid.uuid4(), tech, held)

    with refused("batch_not_open"):
        release(uuid.uuid4(), tech, held)


@pytest.mark.parametrize("person", ["read_only", "no_role"])
def test_ac18_read_only_and_no_role_may_not_release(
    person: str, held: int, request: pytest.FixtureRequest
) -> None:
    with not_allowed():
        release(uuid.uuid4(), request.getfixturevalue(person), held)


def test_ac15_done_by_on_quarantine_and_release(
    supervisor: User, tech: User, parent: int
) -> None:
    kept = quarantine(uuid.uuid4(), supervisor, parent, 1, staff_id=tech.pk)
    freed = release(uuid.uuid4(), supervisor, kept.batch_ids[0], staff_id=tech.pk)

    events = Event.objects.filter(
        operation_id__in=[kept.operation_id, freed.operation_id]
    )
    assert events.count() == 3
    assert {(e.staff_id, e.recorded_by_id) for e in events} == {
        (tech.pk, supervisor.pk)
    }


# ------------------------------------------------------------- no migration (§3)
def test_s3_no_migration_is_needed() -> None:
    from django.core.management import call_command

    call_command("makemigrations", "--check", "--dry-run", stdout=StringIO())


def test_the_session_is_a_plain_value() -> None:
    """`used` follows the numbers; a session can't be changed in place."""
    session = contaminated()

    assert (session.used, replace(session, kept=0).used) == (4, 5)
    with pytest.raises(AttributeError):
        session.taken = 7  # type: ignore[misc]
