"""U5.8b F2–F7, design §4.4, §5, §10: the Transfer, Correct and Subculture
pages when units cross, and the figures after.

Contracts G2 fixed (where §4.4 and §5 left them open):

- Transfer posts `count_unit`, `container_type`, `qty_in` and
  `plants_per_vessel` besides U1.6's fields, all optional. They are on the
  page only from a plant batch or a vessel batch outside S0.
- `count_unit` missing or the source's unit means "keep it"; the form drops
  the unit fields that don't apply (a same-unit move, an existing batch), so
  a stale hidden value never blocks a save (the U1.6 G4 M3 rule). The service
  refuses them when a hand-made `Move` sends them anyway (test_move_units.py).
- The in-number is labelled "Plants in" from a vessel batch and "Vessels in"
  from a plant batch. A vessel source's page carries
  `data-per-vessel="<per_vessel(source)>"` and loads
  `batches/transfer-form.js` (a file, no inline script).
- The check step names the number in and the new batch's own container
  ("48 plants", "4-inch pot"), never "as now" when the unit changes.
- Correct: a cross-unit transfer's page has no `qty` field; any paired check
  step names the other side only when the quantity changed.
- Subculture posts `plants_per_vessel`; its initial value is the parent's
  number for a numbered vessel parent, else empty. The form drops it when
  the children count plants, so the prefill never blocks such a session.

The source is `PHL004 · B001`: 24 vessels in Magenta boxes, Lab at P2, 5 a
vessel. The plant batch is `PHL004 · B002`: 25 plants in 4-inch pots,
Nursery at A1.

Red until G3: the pages have none of the new fields, words or behaviour.
"""

import re
import uuid
from datetime import timedelta
from typing import Any

import pytest
from django.contrib.auth.models import User
from django.test import Client

from cucumber.accounts.tests.helpers import text
from cucumber.batches.availability import sellable
from cucumber.batches.dashboard import NowCell, stage_now
from cucumber.batches.models import Batch
from cucumber.batches.tests.conftest import counted_as, started
from cucumber.batches.tests.fixes import client, event_page, written
from cucumber.batches.tests.growth_measured import started_on
from cucumber.batches.tests.test_batch_pages import batch_page, field_names, words
from cucumber.batches.tests.test_move_pages import FIELDS, UNIT_FIELDS, transfer_form
from cucumber.batches.tests.test_subculture_pages import options, sub_form
from cucumber.core.dates import bangkok_today
from cucumber.core.tests.stock import days_ago, intake_into_new_batch, live_count
from cucumber.events.models import Event
from cucumber.events.moves import Move, transfer
from cucumber.events.subculture import session_batches, subculture_session
from cucumber.events.tests.test_subculture_services import a_session
from cucumber.plants.tests.conftest import plant_in

pytestmark = pytest.mark.django_db


# ------------------------------------------------------------------ helpers
def plants_batch(by: User, plant: int, qty: int = 25, **overrides: object) -> int:
    values: dict[str, object] = {
        "location_code": "nursery",
        "stage_code": "A1",
        "count_unit": "plant",
        "container_type_code": "pot_4in",
        "plants_per_vessel": None,
        "qty": qty,
        **overrides,
    }
    return started(by, plant, **values)


def to_plants(**overrides: object) -> dict[str, object]:
    """10 vessels into a new Nursery batch of 48 plants in 4-inch pots at A1."""
    values: dict[str, object] = {
        "count_unit": "plant",
        "container_type": "pot_4in",
        "qty_in": "48",
        "plants_per_vessel": "",
        **overrides,
    }
    return transfer_form(**values)


def value_of(response: Any, name: str) -> str | None:
    """The `value` of the input named `name`, None when it has none."""
    found = re.search(rf'<input[^>]*name="{name}"[^>]*>', text(response))
    assert found, f"no field {name}"
    value = re.search(r'value="([^"]*)"', found.group(0))
    return value.group(1) if value else None


def moved_by_hand(by: User, source: int, **values: object) -> uuid.UUID:
    """10 vessels into 48 plants, through the service; the operation's id."""
    operation = uuid.uuid4()
    move = {
        "qty": 10,
        "destination_id": None,
        "stage_code": "A1",
        "media_code": None,
        "count_unit": "plant",
        "container_type_code": "pot_4in",
        "qty_in": 48,
        **values,
    }
    transfer(operation, by, source, Move(**move))  # type: ignore[arg-type]
    return operation


@pytest.fixture
def tech_client(tech: User) -> Client:
    return client(tech)


@pytest.fixture
def supervisor_client(supervisor: User) -> Client:
    return client(supervisor)


@pytest.fixture
def source(tech: User, fix_plant: int) -> int:
    """PHL004 · B001: 24 vessels, Lab at P2, 5 a vessel."""
    return started(tech, fix_plant, qty=24)


@pytest.fixture
def plants(tech: User, fix_plant: int, source: int) -> int:
    """PHL004 · B002: 25 plants, Nursery at A1."""
    return plants_batch(tech, fix_plant)


# ---------------------------------------------------- the Transfer page (§5.2)
@pytest.mark.parametrize(
    ("kind", "asks"),
    [
        ({}, True),
        ({"plants_per_vessel": None}, True),
        (
            {
                "location_code": "nursery",
                "stage_code": "A1",
                "count_unit": "plant",
                "plants_per_vessel": None,
            },
            True,
        ),
        ({"stage_code": "S0", "plants_per_vessel": None}, False),
        ({"stage_code": "S0", "count_unit": "mg", "plants_per_vessel": None}, False),
        ({"stage_code": "S0", "count_unit": "seed", "plants_per_vessel": None}, False),
    ],
)
def test_s5_2_counts_and_the_in_number_only_from_plants_or_vessels_outside_s0(
    tech: User, tech_client: Client, fix_plant: int, kind: dict[str, object], asks: bool
) -> None:
    batch = started(tech, fix_plant, **({"qty": 24} | kind))

    response = tech_client.get(batch_page(batch, "transfer"))

    expected = FIELDS["transfer"] | (UNIT_FIELDS if asks else set())
    assert field_names(response) == expected


def test_s5_2_from_vessels_the_in_number_is_plants_in(
    tech_client: Client, source: int
) -> None:
    response = tech_client.get(batch_page(source, "transfer"))

    shown = words(response)
    assert "Plants in" in shown and "Vessels in" not in shown
    assert sorted(options(response, "count_unit")) == ["plant", "vessel"]


def test_s5_2_from_plants_the_in_number_is_vessels_in(
    tech: User, tech_client: Client, fix_plant: int
) -> None:
    response = tech_client.get(batch_page(plants_batch(tech, fix_plant), "transfer"))

    shown = words(response)
    assert "Vessels in" in shown and "Plants in" not in shown
    assert "data-per-vessel" not in text(response)


@pytest.mark.parametrize(("number", "factor"), [(5, "5"), (None, "1")])
def test_f2_the_prefill_s_factor_rides_on_the_page(
    tech: User, tech_client: Client, fix_plant: int, number: int | None, factor: str
) -> None:
    batch = started(tech, fix_plant, qty=24, plants_per_vessel=number)

    page = text(tech_client.get(batch_page(batch, "transfer")))

    assert f'data-per-vessel="{factor}"' in page
    assert re.search(r'<script[^>]*src="[^"]*batches/transfer-form\.js"', page)


def test_f5_the_existing_batch_list_names_each_batch_s_unit(
    tech_client: Client, source: int, plants: int
) -> None:
    response = tech_client.get(batch_page(source, "transfer"))

    assert "PHL004 · B002 · A1 · 25 plants" in words(response)
    assert str(plants) in options(response, "destination")


# ------------------------------------------------------ check step and save
def test_s5_2_the_new_batch_check_step_names_both_units_and_the_container(
    tech_client: Client, source: int
) -> None:
    before = written()

    response = tech_client.post(batch_page(source, "transfer"), to_plants(step="check"))

    assert response.status_code == 200
    shown = words(response)
    assert "10 vessels from PHL004 · B001 (Lab)" in shown
    assert "48 plants" in shown and "4-inch pot" in shown
    assert "as now" not in shown
    assert "PHL004 · B001 will hold 14 vessels (now 24)." in shown
    assert written() == before


def test_s5_2_the_existing_batch_check_step_says_both_counts_in_their_units(
    tech_client: Client, source: int, plants: int
) -> None:
    response = tech_client.post(
        batch_page(source, "transfer"),
        transfer_form(
            step="check", into="existing", destination=str(plants), qty_in="48"
        ),
    )

    shown = words(response)
    assert "PHL004 · B001 will hold 14 vessels (now 24)." in shown
    assert "PHL004 · B002 will hold 73 plants (now 25)." in shown


def test_f2_a_cross_unit_transfer_saves_from_the_page(
    tech_client: Client, source: int
) -> None:
    response = tech_client.post(batch_page(source, "transfer"), to_plants())

    assert response.status_code == 302
    new = Batch.objects.get(parent_batch_id=source, origin="transfer")
    assert counted_as(new.pk) == ("plant", "pot_4in", None)
    assert (live_count(source), new.live_count) == (14, 48)


def test_f2_plants_go_back_into_vessels_from_the_page(
    tech: User, tech_client: Client, fix_plant: int
) -> None:
    nursery = plants_batch(tech, fix_plant, qty=40)
    form = transfer_form(
        qty="30",
        stage="P2",
        media_code="M001",
        count_unit="vessel",
        container_type="magenta_box",
        qty_in="6",
        plants_per_vessel="5",
    )

    tech_client.post(batch_page(nursery, "transfer"), form)

    new = Batch.objects.get(parent_batch_id=nursery, origin="transfer")
    assert counted_as(new.pk) == ("vessel", "magenta_box", 5)
    assert (live_count(nursery), new.live_count) == (10, 6)


def test_f2_no_in_number_is_said_on_the_page_and_nothing_is_saved(
    tech_client: Client, source: int
) -> None:
    before = written()

    response = tech_client.post(batch_page(source, "transfer"), to_plants(qty_in=""))

    assert "Enter a whole number, 1 or more." in words(response)
    assert written() == before


@pytest.mark.parametrize(
    "stale",
    [
        {"count_unit": "vessel", "qty_in": "50", "container_type": "pot_4in"},
        {"count_unit": "vessel", "plants_per_vessel": "4"},
        {"count_unit": "", "qty_in": "50"},
    ],
)
def test_g4_m3_a_stale_unit_field_never_blocks_a_same_unit_transfer(
    tech_client: Client, source: int, stale: dict[str, str]
) -> None:
    tech_client.post(batch_page(source, "transfer"), transfer_form(**stale))

    new = Batch.objects.get(parent_batch_id=source, origin="transfer")
    assert counted_as(new.pk) == ("vessel", "magenta_box", 5)
    assert new.live_count == 10


def test_g4_m3_a_stale_unit_field_never_blocks_an_existing_same_unit_transfer(
    tech: User, tech_client: Client, fix_plant: int, source: int
) -> None:
    nursery = started(tech, fix_plant, location_code="nursery", stage_code="A1")
    form = transfer_form(
        into="existing",
        destination=str(nursery),
        count_unit="plant",
        container_type="pot_4in",
        qty_in="50",
    )

    tech_client.post(batch_page(source, "transfer"), form)

    assert (live_count(source), live_count(nursery)) == (14, 22)


# ------------------------------------------------------ the Correct page (F4)
@pytest.fixture
def deflasked(tech: User, fix_plant: int) -> uuid.UUID:
    """10 of 24 vessels dated 3 days ago became 48 plants yesterday."""
    source = started_on(tech, fix_plant, 3, qty=24)
    return moved_by_hand(tech, source, occurred_at=days_ago(1, 9))


def sides(operation: uuid.UUID) -> list[Event]:
    return list(Event.objects.filter(operation_id=operation).order_by("id"))


@pytest.mark.parametrize("side", [0, 1])
def test_f4_a_cross_unit_transfer_s_correct_page_offers_no_quantity(
    supervisor_client: Client, deflasked: uuid.UUID, side: int
) -> None:
    response = supervisor_client.get(event_page(sides(deflasked)[side].pk, "correct"))

    assert response.status_code == 200
    names = field_names(response)
    assert "qty" not in names and "date" in names


def test_f4_a_date_fix_check_step_does_not_claim_the_same_quantity(
    supervisor_client: Client, deflasked: uuid.UUID
) -> None:
    into = sides(deflasked)[1]
    before = written()
    day = (bangkok_today() - timedelta(days=2)).isoformat()

    response = supervisor_client.post(
        event_page(into.pk, "correct"),
        {"operation_id": str(uuid.uuid4()), "step": "check", "date": day, "note": ""},
    )

    assert response.status_code == 200
    shown = words(response)
    assert "Correct the" in shown
    assert "changes the same way" not in shown
    assert written() == before


def test_f4_a_same_unit_quantity_fix_still_names_the_other_side(
    tech: User, supervisor_client: Client, fix_plant: int, source: int
) -> None:
    nursery = started(tech, fix_plant, location_code="nursery", stage_code="A1")
    operation = moved_by_hand(
        tech,
        source,
        destination_id=nursery,
        count_unit=None,
        container_type_code=None,
        qty_in=None,
    )
    out = sides(operation)[0]

    response = supervisor_client.post(
        event_page(out.pk, "correct"),
        {"operation_id": str(uuid.uuid4()), "step": "check", "qty": "6", "note": ""},
    )

    assert "PHL004 · B002 changes the same way (+10 → +6)." in words(response)


# --------------------------------------------------- the Subculture page (F6)
@pytest.mark.parametrize(
    ("kind", "initial"),
    [
        ({}, "5"),
        ({"plants_per_vessel": None}, None),
        ({"count_unit": "plant", "plants_per_vessel": None}, None),
    ],
)
def test_f6_plants_per_vessel_starts_on_the_parent_s_number(
    tech: User,
    tech_client: Client,
    fix_plant: int,
    kind: dict[str, object],
    initial: str | None,
) -> None:
    parent = started(tech, fix_plant, **kind)

    response = tech_client.get(batch_page(parent, "subculture"))

    assert (value_of(response, "plants_per_vessel") or None) == initial


def test_f6_vessel_children_saved_from_the_page_carry_the_number(
    tech_client: Client, fix_batch: int
) -> None:
    form = sub_form(
        count_unit="vessel", container_type="magenta_box", plants_per_vessel="4"
    )

    tech_client.post(batch_page(fix_batch, "subculture"), form)

    children = Batch.objects.filter(parent_batch_id=fix_batch, origin="subculture")
    assert {counted_as(c.pk) for c in children} == {("vessel", "magenta_box", 4)}


def test_f6_a_prefilled_number_never_blocks_plant_children(
    tech_client: Client, fix_batch: int
) -> None:
    """The field is hidden when Counts is plants, its prefill still sent."""
    form = sub_form(count_unit="plant", plants_per_vessel="5")

    tech_client.post(batch_page(fix_batch, "subculture"), form)

    children = Batch.objects.filter(parent_batch_id=fix_batch, origin="subculture")
    assert {counted_as(c.pk) for c in children} == {("plant", "jar", None)}


# ------------------------------------------------------- the figures (F7)
def test_f7_chart_1_counts_the_new_plants_once_and_the_rest_as_about(
    tech: User, supervisor: User, fix_plant: int, source: int
) -> None:
    moved_by_hand(tech, source)

    found = stage_now(supervisor, fix_plant)

    assert NowCell("A1", "plant", False, 1, 48, False) in found
    assert NowCell("P2", "plant", False, 1, 70, True) in found
    assert len(found) == 2


def test_f7_availability_reads_as_if_the_batches_were_started_so(
    tech: User, fix_plant: int, source: int
) -> None:
    """48 plants at P4 (saleable) and 14 vessels at P2 (not yet): the same as
    that stock entered directly."""
    moved_by_hand(tech, source, stage_code="P4")
    twin = plant_in("portfolio", tech.pk, sku="PHL005", full_name="Twin Plant")
    started(tech, twin, qty=14)
    plants_batch(tech, twin, qty=48, stage_code="P4")

    found = sellable([fix_plant, twin])

    assert (found[fix_plant].units_available, found[fix_plant].is_estimate) == (
        48,
        False,
    )
    twin_found = found[twin]
    assert (twin_found.units_available, twin_found.is_estimate) == (48, False)


def test_f7_a_session_s_numbered_children_read_as_about(
    tech: User, supervisor: User, fix_plant: int
) -> None:
    parent = intake_into_new_batch(tech, fix_plant, 20, location="lab", stage="P2")
    operation = uuid.uuid4()

    subculture_session(
        operation,
        tech,
        parent,
        a_session(
            taken=2,
            children=2,
            per_child=3,
            count_unit="vessel",
            container_type_code="magenta_box",
            plants_per_vessel=4,
        ),
    )

    made = {b.pk for b in session_batches(operation)}
    assert len(made) == 2
    assert NowCell("P1", "plant", False, 2, 24, True) in stage_now(
        supervisor, fix_plant
    )
