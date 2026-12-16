"""U1.7 AC17, AC18, design F10–F13, F16, §4.4: the Start page's two rules
carried from U1.6.

- A new batch in the Lab before P4 needs a medium (`batch_needs_medium`, the
  Transfer page's rule renamed); a seed lot (`S0`) needs none. The medium is
  written on the Intake at the Lab only.
- A blank stage at the Nursery is for a Collection plant only
  (`batch_blank_stage_collection_only`), the status judged as it will be once
  saved: a Candidate with a source counts as Collection (Q2 a).

Both are checked after the operation row is written, so a resend still gets
"Already saved" after the plant has changed (F16).

Contracts fixed here: `Start.media_code`; the Start page posts `media_code`
and shows the refusals under Medium and Stage.

Red until G3: `start_batch` writes no medium and checks neither rule.
"""

import uuid

import pytest
from django.contrib.auth.models import User
from django.test import Client

from cucumber.accounts.tests.helpers import text
from cucumber.batches.services import start_batch
from cucumber.batches.tests.conftest import (
    a_start,
    batch_of,
    plant_status,
    started,
    written,
)
from cucumber.batches.tests.test_batch_pages import (
    HTMX,
    client_of,
    start_form,
    start_page,
    words,
)
from cucumber.core.refusals import MESSAGES
from cucumber.core.tests.rows import as_system, update
from cucumber.core.tests.stock import refused
from cucumber.core.tests.test_practice_page import error_under
from cucumber.events.models import Event
from cucumber.plants.tests.conftest import plant_in

pytestmark = pytest.mark.django_db

NURSERY_BLANK = {"location_code": "nursery", "stage_code": None}


def intake_of(batch: int) -> Event:
    return Event.objects.get(batch_id=batch, action="intake")


@pytest.fixture
def collection(user: int) -> int:
    return plant_in("collection", user)


@pytest.fixture
def portfolio(user: int) -> int:
    return plant_in("portfolio", user, sku="PHL004", full_name="Birkin")


# ------------------------------------------------------- the medium (AC17)
@pytest.mark.parametrize("stage", ["P1", "P2"])
def test_ac17_a_lab_batch_before_p4_without_a_medium_is_refused(
    tech: User, collection: int, stage: str
) -> None:
    with refused("batch_needs_medium"):
        started(tech, collection, stage_code=stage, media_code=None)

    assert written() == (0, 0)


def test_ac17_a_lab_batch_with_a_medium_saves_it_on_the_intake(
    tech: User, collection: int
) -> None:
    batch = started(tech, collection, stage_code="P1", media_code="M001")

    assert intake_of(batch).media_code_id == "M001"


def test_ac17_a_lab_batch_at_p4_needs_no_medium(tech: User, collection: int) -> None:
    batch = started(tech, collection, stage_code="P4", media_code=None)

    assert batch_of(batch).stage_id == "P4"
    assert intake_of(batch).media_code_id is None


def test_f11_a_seed_lot_in_the_lab_needs_no_medium(tech: User, collection: int) -> None:
    batch = started(
        tech,
        collection,
        stage_code="S0",
        count_unit="seed",
        plants_per_vessel=None,
        qty=400,
        media_code=None,
    )

    assert batch_of(batch).stage_id == "S0"


def test_f10_a_medium_at_the_nursery_is_not_written(
    tech: User, collection: int
) -> None:
    batch = started(
        tech, collection, location_code="nursery", stage_code="A1", media_code="M001"
    )

    assert intake_of(batch).media_code_id is None


# ---------------------------------------------- the blank Nursery stage (AC18)
def test_ac18_a_collection_plants_nursery_batch_may_have_no_stage(
    tech: User, collection: int
) -> None:
    batch = started(tech, collection, **NURSERY_BLANK)

    assert batch_of(batch).stage_id is None


def test_ac18_a_portfolio_plants_nursery_batch_needs_a_stage(
    tech: User, portfolio: int
) -> None:
    with refused("batch_blank_stage_collection_only"):
        started(tech, portfolio, **NURSERY_BLANK)

    assert written() == (0, 0)


def test_q2_a_candidate_with_a_source_may_start_a_blank_stage_nursery_batch(
    tech: User, user: int
) -> None:
    """Judged as it will be once saved: it becomes Collection in this save."""
    candidate = plant_in("candidate", user)

    batch = started(tech, candidate, **NURSERY_BLANK)

    assert batch_of(batch).stage_id is None
    assert plant_status(candidate) == "collection"


# -------------------------------------------------- "Already saved" first (F16)
def test_f16_a_resend_after_the_plant_left_collection_is_already_saved(
    tech: User, user: int
) -> None:
    collection = plant_in("collection", user, sku="PHL007")
    operation_id = uuid.uuid4()
    start = a_start(**NURSERY_BLANK)
    first = start_batch(operation_id, tech, collection, start)
    with as_system():
        update("plants", collection, {"status": "portfolio"})

    again = start_batch(operation_id, tech, collection, start)

    assert again.already_saved
    assert again.batch_ids == first.batch_ids


def test_sec_l4_a_start_resent_by_someone_else_is_refused(
    tech: User, other_tech: User, collection: int
) -> None:
    operation_id = uuid.uuid4()
    start_batch(operation_id, tech, collection, a_start(**NURSERY_BLANK))

    with refused("operation_saved_by_other"):
        start_batch(operation_id, other_tech, collection, a_start(**NURSERY_BLANK))


# ------------------------------------------------------------ the page (§5.2)
@pytest.fixture
def tech_client(tech: User) -> Client:
    return client_of(tech)


def test_f10_the_start_page_offers_a_medium(
    tech_client: Client, collection: int
) -> None:
    response = tech_client.get(start_page(collection))

    assert 'name="media_code"' in text(response)
    assert 'value="M001"' in text(response)
    assert "Needed in the Lab before P4" in words(response)


@pytest.mark.parametrize(("headers", "status"), [({}, 200), (HTMX, 422)])
def test_ac17_the_page_says_a_medium_is_needed_and_saves_nothing(
    tech_client: Client, collection: int, headers: dict[str, str], status: int
) -> None:
    response = tech_client.post(
        start_page(collection),
        start_form(stage="P1", media_code=""),
        headers=headers,
    )

    assert response.status_code == status
    assert MESSAGES["batch_needs_medium"] in words(response)
    assert MESSAGES["batch_needs_medium"] in error_under(text(response), "media_code")
    assert written() == (0, 0)


def test_ac17_the_page_saves_the_medium(tech_client: Client, collection: int) -> None:
    tech_client.post(start_page(collection), start_form(stage="P1"))

    [intake] = Event.objects.filter(action="intake")
    assert intake.media_code_id == "M001"


@pytest.mark.parametrize(("headers", "status"), [({}, 200), (HTMX, 422)])
def test_ac18_the_page_says_a_portfolio_plant_needs_a_stage(
    tech_client: Client, portfolio: int, headers: dict[str, str], status: int
) -> None:
    form = start_form(location="nursery", stage="", media_code="")

    response = tech_client.post(start_page(portfolio), form, headers=headers)

    assert response.status_code == status
    message = MESSAGES["batch_blank_stage_collection_only"]
    assert message in words(response)
    assert message in error_under(text(response), "stage")
    assert written() == (0, 0)
