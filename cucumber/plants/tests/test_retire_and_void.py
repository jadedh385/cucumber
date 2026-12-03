"""U1.2 AC6–AC8, AC10, AC16, design §4.2, §4.4, §6.1, §8: the other moves.

Demote keeps the SKU. Retire keeps name, `PLT` and SKU and is refused by an
open batch. Bring back returns to the status before retiring, by history,
else by source. Void frees the name and is refused by any batch. Retire and
Void need a listed reason; every move but Promote needs a note.

Contracts G2 fixed: the history row's `reason` is "<label>: <note>" for
Retire and Void, the note for Demote and Bring back (§6.1).
"""

from typing import Any

import pytest
from django.contrib.auth.models import User

from cucumber.core.refusals import MESSAGES
from cucumber.core.tests.rows import (
    as_system,
    db_now,
    insert,
    make_batch,
    make_vendor,
    update,
)
from cucumber.core.tests.stock import refused
from cucumber.core.tests.trail import (
    DUPLICATE_ENTRY,
    NO_LONGER_GROWN,
    audit_mark,
    only_row,
)
from cucumber.ids.formats import batch_id, plant_id
from cucumber.plants.lifecycle import Move, change_status
from cucumber.plants.models import Plant
from cucumber.plants.search import search_plants
from cucumber.plants.services import reclassify_genus, register_plant
from cucumber.plants.tests.conftest import (
    FROM_FOR,
    a_change,
    a_plant,
    history_of,
    moved_before,
    plant_in,
    refusal_of,
    status_of,
)
from cucumber.references.tests.support import ARCHIVE_REASON

pytestmark = pytest.mark.django_db

NOTED_MOVES = [Move.DEMOTE, Move.RETIRE, Move.BRING_BACK, Move.VOID]
RETIRE = a_change(Move.RETIRE, "collection", note="rot after the flood")


def reason_switched_off(code: str) -> None:
    with as_system(ARCHIVE_REASON):
        update("reasons", code, {"active": False}, "code")


def retire(admin: User, plant: int, from_status: str) -> None:
    change_status(admin, plant, a_change(Move.RETIRE, from_status))


def bring_back(admin: User, plant: int) -> str:
    change_status(admin, plant, a_change(Move.BRING_BACK, "retired"))
    return status_of(plant)[0]


# ------------------------------------------------------------- Demote (AC6)
def test_ac6_demote_keeps_the_sku_on_the_plant_and_in_the_register(
    admin: User, user: int
) -> None:
    plant = plant_in("portfolio", user, sku="PHL004")

    change_status(admin, plant, a_change(Move.DEMOTE, "portfolio", note="slow"))

    assert status_of(plant) == ("collection", "PHL004")
    [row] = history_of(plant)
    assert (row.from_status, row.to_status, row.sku_assigned, row.reason) == (
        "portfolio",
        "collection",
        None,
        "slow",
    )
    assert search_plants("PHL004").opens.pk == plant  # type: ignore[union-attr]


# ------------------------------------------------------------- Retire (AC7)
@pytest.mark.parametrize(
    ("status", "overrides"),
    [
        ("candidate", {"source": "gift"}),
        ("candidate", {"source": None}),  # Q3 at G1: migration 0006
        ("collection", {}),
        ("portfolio", {"sku": "PHL004"}),
    ],
    ids=["candidate", "candidate-no-source", "collection", "portfolio"],
)
def test_ac7_retire_keeps_name_number_and_sku(
    admin: User, user: int, status: str, overrides: dict[str, Any]
) -> None:
    plant = plant_in(status, user, full_name="gloriosum", **overrides)

    change_status(admin, plant, a_change(Move.RETIRE, status))

    stored = Plant.objects.get(pk=plant)
    assert (stored.status, stored.full_name, stored.pk) == (
        "retired",
        "gloriosum",
        plant,
    )
    assert stored.sku_id == overrides.get("sku")


def test_s6_1_the_history_keeps_the_reason_s_label_and_the_note(
    admin: User, user: int
) -> None:
    plant = plant_in("collection", user)

    change_status(admin, plant, RETIRE)

    assert history_of(plant)[0].reason == "No longer grown: rot after the flood"


def test_ac7_an_open_batch_refuses_retire_naming_it(admin: User, user: int) -> None:
    plant = plant_in("collection", user)
    batch = make_batch(plant, user)

    got = refusal_of(lambda: change_status(admin, plant, RETIRE))

    assert (got.rule, got.message) == (
        "plant_has_open_batch",
        f"Batch {batch_id(batch)} is still open. Close or void it first.",
    )
    assert status_of(plant)[0] == "collection"


@pytest.mark.parametrize("batch_status", ["closed", "voided"])
def test_ac7_closed_and_voided_batches_don_t_block_retire(
    admin: User, user: int, batch_status: str
) -> None:
    plant = plant_in("collection", user)
    make_batch(plant, user, status=batch_status, **{f"{batch_status}_at": db_now()})

    change_status(admin, plant, RETIRE)

    assert status_of(plant)[0] == "retired"


# --------------------------------------------------------- Bring back (AC8)
@pytest.mark.parametrize(
    ("status", "overrides"),
    [
        ("candidate", {"source": None}),
        ("collection", {}),
        ("portfolio", {"sku": "PHL004"}),
    ],
    ids=["candidate", "collection", "portfolio"],
)
def test_ac8_bring_back_returns_to_the_status_before_retiring(
    admin: User, user: int, status: str, overrides: dict[str, Any]
) -> None:
    plant = plant_in(status, user, **overrides)
    retire(admin, plant, status)

    assert bring_back(admin, plant) == status
    assert status_of(plant)[1] == overrides.get("sku")
    assert history_of(plant)[-1].reason == "checked by hand"


def test_ac8_a_genus_change_while_retired_is_skipped(admin: User, user: int) -> None:
    plant = plant_in("portfolio", user, sku="PHL004")
    retire(admin, plant, "portfolio")
    with as_system():
        insert("genera", {"code": "ANT", "name": "Anthurium", "active": True}, "code")
    reclassify_genus(admin, plant, "ANT")  # writes retired → retired

    assert bring_back(admin, plant) == "portfolio"
    assert status_of(plant) == ("portfolio", "ANT001")


@pytest.mark.parametrize(
    ("source", "back_to"), [("gift", "collection"), (None, "candidate")]
)
def test_s4_4_without_history_it_comes_back_by_its_source(
    admin: User, user: int, source: str | None, back_to: str
) -> None:
    """An imported Retired plant (U1.10a) has no history row."""
    plant = plant_in("retired", user, source=source)

    assert bring_back(admin, plant) == back_to


def test_ac8_a_purchase_can_t_come_back_to_portfolio_without_its_link(
    admin: User, user: int
) -> None:
    plant = plant_in("retired", user, sku="PHL004", source="purchase")
    moved_before(plant, "portfolio", "retired", admin, minutes_ago=60)

    with refused("plant_needs_zoho_link"):
        change_status(admin, plant, a_change(Move.BRING_BACK, "retired"))

    assert status_of(plant) == ("retired", "PHL004")


def test_g4_bring_back_refuses_a_plant_whose_source_was_cleared(
    admin: User, user: int
) -> None:
    plant = plant_in("retired", user, source=None)
    moved_before(plant, "collection", "retired", admin, minutes_ago=60)

    with refused("plant_needs_source"):
        change_status(admin, plant, a_change(Move.BRING_BACK, "retired"))

    assert status_of(plant)[0] == "retired"


def test_ac8_a_linked_purchase_comes_back_to_portfolio(admin: User, user: int) -> None:
    plant = plant_in(
        "portfolio", user, sku="PHL004", source="purchase",
        vendor_id=make_vendor(), zoho_ref="ZR-1",
    )  # fmt: skip
    retire(admin, plant, "portfolio")

    assert bring_back(admin, plant) == "portfolio"


# --------------------------------------------------------------- Void (AC10)
@pytest.mark.parametrize("status", ["candidate", "collection", "portfolio", "retired"])
def test_ac10_void_from_every_status_but_voided_keeps_number_and_sku(
    admin: User, user: int, status: str
) -> None:
    sku = "PHL004" if status == "portfolio" else None
    plant = plant_in(status, user, sku=sku)

    change_status(admin, plant, a_change(Move.VOID, status))

    assert status_of(plant) == ("voided", sku)


def test_ac10_a_voided_plant_s_name_is_free_again(
    admin: User, tech: User, user: int, adding_on: None
) -> None:
    name = "erubescens 'Pink Princess'"
    plant = plant_in("collection", user, full_name=name)
    change_status(admin, plant, a_change(Move.VOID, "collection"))

    new, created = register_plant(tech, a_plant(full_name=name))

    assert created and new.pk != plant


def test_ac10_the_id_search_still_opens_a_voided_plant(admin: User, user: int) -> None:
    plant = plant_in("portfolio", user, sku="PHL004")
    change_status(admin, plant, a_change(Move.VOID, "portfolio"))

    for typed in (plant_id(plant), "PHL004"):
        opened = search_plants(typed).opens
        assert opened is not None and opened.pk == plant, typed


@pytest.mark.parametrize("batch_status", ["open", "closed", "voided"])
def test_ac10_any_batch_refuses_void(admin: User, user: int, batch_status: str) -> None:
    plant = plant_in("collection", user)
    stamp = {} if batch_status == "open" else {f"{batch_status}_at": db_now()}
    make_batch(plant, user, status=batch_status, **stamp)

    got = refusal_of(
        lambda: change_status(admin, plant, a_change(Move.VOID, "collection"))
    )

    assert (got.rule, got.message) == (
        "plant_has_batches",
        "This plant has batches, so it can't be voided. Retire it instead.",
    )
    assert status_of(plant)[0] == "collection"


# ---------------------------------------------------- reasons (Q1 at G1)
@pytest.mark.parametrize(
    ("move", "code", "rule"),
    [
        (Move.RETIRE, "", "reason_required"),
        (Move.RETIRE, DUPLICATE_ENTRY, "reason_wrong_list"),
        (Move.VOID, "", "reason_required"),
        (Move.VOID, NO_LONGER_GROWN, "reason_wrong_list"),
    ],
)
def test_q1_retire_and_void_need_a_reason_from_their_own_list(
    admin: User, user: int, move: Move, code: str, rule: str
) -> None:
    plant = plant_in("collection", user)

    with refused(rule):
        change_status(admin, plant, a_change(move, "collection", reason_code=code))

    assert status_of(plant)[0] == "collection"


def test_q1_a_switched_off_reason_is_refused(admin: User, user: int) -> None:
    plant = plant_in("collection", user)
    reason_switched_off(NO_LONGER_GROWN)

    with refused("reason_wrong_list"):
        change_status(admin, plant, RETIRE)


# ------------------------------------------------------------------- notes
@pytest.mark.parametrize("move", NOTED_MOVES)
def test_g4_a_multi_line_note_is_kept_as_one_line(
    admin: User, user: int, move: Move
) -> None:
    status = FROM_FOR[move]
    plant = plant_in(status, user, sku="PHL004" if status == "portfolio" else None)

    change_status(
        admin, plant, a_change(move, status, note="first line\r\nsecond line")
    )

    assert (history_of(plant)[-1].reason or "").endswith("first line second line")


@pytest.mark.parametrize(
    ("note", "rule"),
    [
        ("", "status_note_required"),
        ("   ", "status_note_required"),
        ("x" * 501, "reason_note_too_long"),
        ("rot\u200b", "status_note_chars"),
    ],
    ids=["blank", "spaces", "too-long", "hidden-character"],
)
@pytest.mark.parametrize("move", NOTED_MOVES)
def test_q1_every_move_but_promote_needs_a_note(
    admin: User, user: int, move: Move, note: str, rule: str
) -> None:
    status = FROM_FOR[move]
    plant = plant_in(status, user, sku="PHL004" if status == "portfolio" else None)

    with refused(rule):
        change_status(admin, plant, a_change(move, status, note=note))

    assert status_of(plant)[0] == status
    assert history_of(plant) == []


def test_a_note_of_500_characters_is_fine(admin: User, user: int) -> None:
    plant = plant_in("collection", user)

    change_status(admin, plant, a_change(Move.RETIRE, "collection", note="x" * 500))

    assert status_of(plant)[0] == "retired"


# ------------------------------------------------------------ audit (AC16)
def test_ac16_retire_s_trail_row_has_the_reason_code_and_note(
    admin: User, user: int
) -> None:
    plant = plant_in("collection", user)
    mark = audit_mark()

    change_status(admin, plant, RETIRE)

    row = only_row(mark, "plants")
    assert row.before is not None and row.after is not None
    assert (row.before["status"], row.after["status"]) == ("collection", "retired")
    assert (row.reason_code, row.note) == (NO_LONGER_GROWN, "rot after the flood")


def test_ac16_void_s_trail_row_has_the_reason_code(admin: User, user: int) -> None:
    plant = plant_in("collection", user)
    mark = audit_mark()

    change_status(admin, plant, a_change(Move.VOID, "collection", note="typo"))

    row = only_row(mark, "plants")
    assert (row.reason_code, row.note) == (DUPLICATE_ENTRY, "typo")


# ------------------------------------------------------------ words (§8)
@pytest.mark.parametrize(
    ("rule", "words"),
    [
        ("status_note_required", "Say why."),
        (
            "status_note_chars",
            "This note has a hidden or control character. Remove it and try again.",
        ),
        ("plant_changed_meanwhile", "This plant is now {status}. Reload to see it."),
        ("plant_move_not_open", "A {status} plant can't be {move}."),
        (
            "plant_needs_intake",
            "A Candidate becomes Collection at its first Intake."
            " It can't be promoted before that.",
        ),
        (
            "plant_needs_zoho_link",
            "This plant was bought: the Admin must add its {missing} first,"
            " on the Zoho link missing list.",
        ),
        (
            "plant_has_open_batch",
            "Batch {batch} is still open. Close or void it first.",
        ),
        (
            "plant_has_batches",
            "This plant has batches, so it can't be voided. Retire it instead.",
        ),
    ],
)
def test_s8_each_new_rule_has_the_design_s_words(rule: str, words: str) -> None:
    assert MESSAGES.get(rule) == words
