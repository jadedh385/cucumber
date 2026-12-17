"""U1.6 AC1–AC5, AC9, AC16–AC20, F9, F12, design §5: the Change stage and
Transfer pages, their batch-page buttons and the history's words.

Contracts G2 fixed (where §5 left them open):

- Pages `/batches/<id>/stage/` and `/batches/<id>/transfer/`, steps `check`,
  `save`, `change` as the U1.5 pages; both land on the batch's page.
- Change stage posts `stage`, `note`, `date`, `operation_id`, `step`;
  Transfer posts `qty`, `into` (`new` or `existing`), `destination` (the
  existing batch's id), `stage`, `media_code`, `note`, `date`,
  `operation_id`, `step`. "Done by" is `staff_id` on both, Supervisor and
  Admin only.
- The Stage field starts on the source's stage; it never offers `S0`, and on
  Change stage not the current stage either.

The source is `PHL004 · B001`: 24 vessels in Magenta boxes, Lab at P2. The
Nursery batch is `PHL004 · B002`: 40 vessels at A1.

Red until G3: neither page exists.
"""

import uuid

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext

from cucumber.accounts.tests.helpers import redirect_target, text
from cucumber.batches.models import Batch
from cucumber.batches.tests.conftest import (
    NOT_WORKERS,
    WORKERS,
    started,
    started_old_mg,
)
from cucumber.batches.tests.fixes import client, said, written
from cucumber.batches.tests.test_batch_pages import (
    HTMX,
    batch_page,
    field_names,
    links,
    words,
)
from cucumber.batches.tests.test_subculture_pages import options, selected
from cucumber.core.dates import bangkok_today
from cucumber.core.tests.rows import make_plant
from cucumber.core.tests.stock import live_count, log
from cucumber.events.models import Event
from cucumber.events.services import close
from cucumber.events.tests.test_subculture_services import quarantined

pytestmark = pytest.mark.django_db

PAGES = ["stage", "transfer"]
BASE = {"note", "date", "operation_id", "step"}
FIELDS = {
    "stage": BASE | {"stage"},
    "transfer": BASE | {"qty", "into", "destination", "stage", "media_code"},
}
# U5.8b F2, F3: asked only from a plant batch or a vessel batch outside S0
UNIT_FIELDS = {"count_unit", "container_type", "qty_in", "plants_per_vessel"}


# ------------------------------------------------------------------ helpers
def stage_form(**overrides: object) -> dict[str, object]:
    return {
        "operation_id": str(uuid.uuid4()),
        "step": "save",
        "stage": "A1",
        "note": "",
        "date": bangkok_today().isoformat(),
        **overrides,
    }


def transfer_form(**overrides: object) -> dict[str, object]:
    """10 vessels into a new Nursery batch at A1."""
    return {
        "operation_id": str(uuid.uuid4()),
        "step": "save",
        "qty": "10",
        "into": "new",
        "destination": "",
        "stage": "A1",
        "media_code": "",
        "note": "",
        "date": bangkok_today().isoformat(),
        **overrides,
    }


FORMS = {"stage": stage_form, "transfer": transfer_form}


@pytest.fixture
def source(tech: User, fix_plant: int) -> int:
    """PHL004 · B001: 24 vessels, Lab at P2."""
    return started(tech, fix_plant, qty=24)


@pytest.fixture
def nursery(tech: User, fix_plant: int, source: int) -> int:
    """PHL004 · B002: 40 vessels, Nursery at A1."""
    return started(tech, fix_plant, location_code="nursery", stage_code="A1", qty=40)


@pytest.fixture
def seed_lot(tech: User, fix_plant: int) -> int:
    return started_old_mg(
        tech,
        fix_plant,
        stage_code="S0",
        plants_per_vessel=None,
        qty=400,
    )


@pytest.fixture
def tech_client(tech: User) -> Client:
    return client(tech)


def history(response: object) -> str:
    shown = words(response)  # type: ignore[arg-type]
    return shown[shown.index("History") :]


# -------------------------------------------------- the Change stage page (§5.2)
def test_s5_2_the_stage_page_asks_for_its_fields(
    tech_client: Client, source: int
) -> None:
    response = tech_client.get(batch_page(source, "stage"))

    assert response.status_code == 200
    assert "no-store" in response["Cache-Control"]
    assert field_names(response) == FIELDS["stage"]
    assert "PHL004 · B001" in words(response)


def test_ac5_the_stage_list_has_no_blank_no_s0_and_not_the_current_stage(
    tech_client: Client, source: int
) -> None:
    offered = options(tech_client.get(batch_page(source, "stage")), "stage")

    assert "" not in offered
    assert "S0" not in offered
    assert "P2" not in offered
    assert "A1" in offered


def test_ac2_the_stage_check_step_says_what_will_be_saved_and_saves_nothing(
    tech_client: Client, source: int
) -> None:
    before = written()

    response = tech_client.post(batch_page(source, "stage"), stage_form(step="check"))

    assert response.status_code == 200
    shown = words(response)
    assert "PHL004 · B001 · 24 vessels: P2 → A1." in shown
    assert "Save" in shown and "Change" in shown
    assert written() == before


def test_ac1_a_stage_change_saves_and_lands_on_the_batch(
    tech_client: Client, source: int
) -> None:
    response = tech_client.post(batch_page(source, "stage"), stage_form(), follow=True)

    assert response.redirect_chain[-1][0] == batch_page(source)
    assert "Stage changed: PHL004 · B001 is at A1." in words(response)
    assert Batch.objects.get(pk=source).stage_id == "A1"
    assert live_count(source) == 24


def test_s5_3_an_htmx_save_is_a_204_with_hx_redirect(
    tech_client: Client, source: int
) -> None:
    response = tech_client.post(batch_page(source, "stage"), stage_form(), headers=HTMX)

    assert response.status_code == 204
    assert redirect_target(response)[0] == batch_page(source)


def test_ac14_a_stage_double_tap_saves_once(tech_client: Client, source: int) -> None:
    form = stage_form()

    tech_client.post(batch_page(source, "stage"), form)
    again = tech_client.post(batch_page(source, "stage"), form, follow=True)

    assert Event.objects.filter(batch_id=source, action="stage_change").count() == 1
    assert again.redirect_chain[-1][0] == batch_page(source)


@pytest.mark.parametrize(("headers", "status"), [({}, 200), (HTMX, 422)])
@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"stage": ""}, "Choose the new stage."),
        ({"note": "bench\x07"}, "has a hidden or control character"),
    ],
)
def test_ac2_a_stage_refusal_is_said_on_the_page_and_nothing_is_saved(
    tech_client: Client,
    source: int,
    overrides: dict[str, str],
    message: str,
    headers: dict[str, str],
    status: int,
) -> None:
    before = written()

    response = tech_client.post(
        batch_page(source, "stage"), stage_form(**overrides), headers=headers
    )

    assert response.status_code == status
    assert message in words(response)
    assert written() == before


def test_ac4_a_seed_lot_has_no_stage_button_and_a_post_is_refused(
    tech_client: Client, seed_lot: int
) -> None:
    assert batch_page(seed_lot, "stage") not in links(
        tech_client.get(batch_page(seed_lot))
    )

    response = tech_client.post(batch_page(seed_lot, "stage"), stage_form(stage="P0"))

    assert said(response, "batch_seed_stage_fixed")
    assert Batch.objects.get(pk=seed_lot).stage_id == "S0"


# ---------------------------------------------------- the Transfer page (§5.2)
def test_s5_2_the_transfer_page_asks_for_its_fields(
    tech_client: Client, source: int, nursery: int
) -> None:
    response = tech_client.get(batch_page(source, "transfer"))

    assert response.status_code == 200
    assert "no-store" in response["Cache-Control"]
    assert field_names(response) == FIELDS["transfer"] | UNIT_FIELDS
    assert "How many (vessels)" in words(response)


def test_s5_2_the_stage_starts_on_the_sources_stage_and_never_offers_s0(
    tech_client: Client, source: int
) -> None:
    response = tech_client.get(batch_page(source, "transfer"))

    assert selected(response, "stage") == ["P2"]
    assert "S0" not in options(response, "stage")


def test_s5_2_the_existing_batch_choice_lists_the_destinations(
    tech_client: Client, source: int, nursery: int
) -> None:
    response = tech_client.get(batch_page(source, "transfer"))

    assert nursery_label(nursery) in words(response)
    assert str(nursery) in options(response, "destination")
    assert source not in [int(v) for v in options(response, "destination") if v]


def nursery_label(nursery: int) -> str:
    return "PHL004 · B002 · A1 · 40 vessels"


def test_s5_2_with_no_destination_the_page_offers_only_a_new_batch(
    tech_client: Client, source: int
) -> None:
    response = tech_client.get(batch_page(source, "transfer"))

    assert options(response, "into") == ["new"]


def test_s5_2_with_a_destination_the_page_offers_both(
    tech_client: Client, source: int, nursery: int
) -> None:
    response = tech_client.get(batch_page(source, "transfer"))

    assert sorted(options(response, "into")) == ["existing", "new"]


def test_s5_2_a_seed_lot_s_page_has_no_stage_to_ask(
    tech_client: Client, seed_lot: int
) -> None:
    response = tech_client.get(batch_page(seed_lot, "transfer"))

    assert "How many (mg)" in words(response)
    assert selected(response, "stage") == []


def test_sec_m3_the_page_needs_no_inline_javascript(
    tech_client: Client, source: int, nursery: int
) -> None:
    page = text(tech_client.get(batch_page(source, "transfer")))

    assert " onchange=" not in page and " onclick=" not in page
    assert "<script>" not in page


# ------------------------------------------------------ check step (AC17, §5.3)
def test_ac17_the_new_batch_check_step_says_what_will_be_saved(
    tech_client: Client, source: int
) -> None:
    before = written()

    response = tech_client.post(
        batch_page(source, "transfer"), transfer_form(step="check")
    )

    assert response.status_code == 200
    shown = words(response)
    assert (
        "10 vessels from PHL004 · B001 (Lab) to a new batch at the Nursery, A1" in shown
    )
    assert "PHL004 · B001 will hold 14 vessels (now 24)." in shown
    assert "Save" in shown and "Change" in shown
    assert written() == before


def test_ac17_the_existing_batch_check_step_says_both_counts_and_the_stage(
    tech_client: Client, source: int, nursery: int
) -> None:
    before = written()

    response = tech_client.post(
        batch_page(source, "transfer"),
        transfer_form(step="check", into="existing", destination=str(nursery)),
    )

    shown = words(response)
    assert (
        "10 vessels from PHL004 · B001 (Lab) into PHL004 · B002 (Nursery, A1)."
    ) in shown
    assert "PHL004 · B001 will hold 14 vessels (now 24)." in shown
    assert "PHL004 · B002 will hold 50 vessels (now 40)." in shown
    assert "The units take B002's stage, A1." in shown
    assert written() == before


def test_ac17_change_sends_the_form_alone_to_htmx(
    tech_client: Client, source: int
) -> None:
    response = tech_client.post(
        batch_page(source, "transfer"), transfer_form(step="change"), headers=HTMX
    )

    assert response.status_code == 200
    assert text(response).lstrip().startswith("<form")
    assert "<html" not in text(response)


# ---------------------------------------------------------------- saving (AC6, AC9)
def test_ac6_a_new_batch_transfer_saves_and_says_the_new_batch(
    tech_client: Client, source: int
) -> None:
    response = tech_client.post(
        batch_page(source, "transfer"), transfer_form(), follow=True
    )

    assert response.redirect_chain[-1][0] == batch_page(source)
    assert (
        "Transfer saved. PHL004 · B002 made at the Nursery."
        " PHL004 · B001 holds 14 vessels."
    ) in words(response)
    assert live_count(source) == 14
    assert Batch.objects.get(parent_batch_id=source).live_count == 10


def test_ac9_an_existing_batch_transfer_saves(
    tech_client: Client, source: int, nursery: int
) -> None:
    response = tech_client.post(
        batch_page(source, "transfer"),
        transfer_form(into="existing", destination=str(nursery)),
        follow=True,
    )

    assert "Transfer saved." in words(response)
    assert (live_count(source), live_count(nursery)) == (14, 50)


def test_ac9_an_existing_transfer_ignores_a_posted_stage_and_medium(
    tech_client: Client, source: int, nursery: int
) -> None:
    tech_client.post(
        batch_page(source, "transfer"),
        transfer_form(
            into="existing", destination=str(nursery), stage="P4", media_code="M001"
        ),
    )

    assert Batch.objects.get(pk=nursery).stage_id == "A1"
    into = Event.objects.get(batch_id=nursery, action="transfer")
    assert (into.stage_to_id, into.media_code_id) == (None, None)


def test_an_existing_transfer_is_not_blocked_by_a_stale_hidden_stage(
    tech_client: Client, source: int, nursery: int
) -> None:
    """The hidden Stage and Medium may hold a value that is no longer valid."""
    response = tech_client.post(
        batch_page(source, "transfer"),
        transfer_form(
            into="existing", destination=str(nursery), stage="NOPE", media_code="NOPE"
        ),
        follow=True,
    )

    assert "Transfer saved." in words(response)
    assert (live_count(source), live_count(nursery)) == (14, 50)


def test_ac14_a_transfer_double_tap_saves_once(
    tech_client: Client, source: int
) -> None:
    form = transfer_form()

    tech_client.post(batch_page(source, "transfer"), form)
    again = tech_client.post(batch_page(source, "transfer"), form, follow=True)

    assert Event.objects.filter(batch_id=source, action="transfer").count() == 1
    assert again.redirect_chain[-1][0] == batch_page(source)
    assert live_count(source) == 14


def test_f9_moving_every_unit_offers_the_close(
    tech_client: Client, source: int
) -> None:
    response = tech_client.post(
        batch_page(source, "transfer"), transfer_form(qty="24"), follow=True
    )

    assert batch_page(source, "close") in links(response)
    assert Batch.objects.get(pk=source).status == "open"


# -------------------------------------------------- refusals under their field
@pytest.mark.parametrize(("headers", "status"), [({}, 200), (HTMX, 422)])
@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"qty": "25"}, "Only 24 vessels left."),
        ({"qty": "0"}, "Enter a whole number, 1 or more."),
        ({"stage": ""}, "Choose the new batch's stage."),
        ({"into": "existing", "destination": ""}, "Choose one of the batches listed."),
    ],
)
def test_ac7_a_transfer_refusal_is_said_on_the_page_and_nothing_is_saved(
    tech_client: Client,
    source: int,
    nursery: int,
    overrides: dict[str, str],
    message: str,
    headers: dict[str, str],
    status: int,
) -> None:
    before = written()

    response = tech_client.post(
        batch_page(source, "transfer"), transfer_form(**overrides), headers=headers
    )

    assert response.status_code == status
    assert message in words(response)
    assert written() == before


def test_sec_m1_an_unlisted_destination_gets_one_message_whatever_the_reason(
    tech: User, tech_client: Client, source: int, nursery: int, fix_plant: int
) -> None:
    """Another plant's, a closed one, an unknown id: nothing learned."""
    other_plant = started(
        tech,
        make_plant(tech.pk, full_name="Other Plant"),
        location_code="nursery",
        stage_code="A1",
        qty=5,
    )
    closed = started(tech, fix_plant, location_code="nursery", stage_code="A1", qty=1)
    log(tech, closed, "out", qty_out=1)
    close(uuid.uuid4(), tech, closed)
    before = written()

    for bad in (other_plant, closed, 999_999):
        response = tech_client.post(
            batch_page(source, "transfer"),
            transfer_form(into="existing", destination=str(bad)),
        )
        assert said(response, "destination_not_listed"), bad
    assert written() == before


def test_ac11_a_quarantined_batch_has_no_transfer_button_and_a_post_is_refused(
    tech: User, tech_client: Client, source: int
) -> None:
    held = quarantined(tech, source, 4)
    assert batch_page(held, "transfer") not in links(tech_client.get(batch_page(held)))

    response = tech_client.post(batch_page(held, "transfer"), transfer_form(qty="1"))

    assert said(response, "batch_quarantined")
    assert live_count(held) == 4


# ------------------------------------------------------------ Done by (AC18)
@pytest.mark.parametrize("name", PAGES)
@pytest.mark.parametrize("person", ["supervisor", "admin"])
def test_ac18_a_reviewer_sees_done_by(
    person: str, name: str, source: int, request: pytest.FixtureRequest
) -> None:
    response = client(request.getfixturevalue(person)).get(batch_page(source, name))

    assert "staff_id" in field_names(response)


@pytest.mark.parametrize("name", PAGES)
def test_ac18_a_tech_has_no_done_by_field(
    name: str, tech_client: Client, source: int
) -> None:
    response = tech_client.get(batch_page(source, name))

    assert response.status_code == 200
    assert "staff_id" not in field_names(response)


@pytest.mark.parametrize("name", PAGES)
def test_ac18_a_supervisor_saves_work_done_by_a_tech(
    name: str, supervisor: User, tech: User, source: int
) -> None:
    before = set(Event.objects.values_list("pk", flat=True))

    client(supervisor).post(
        batch_page(source, name), FORMS[name](staff_id=str(tech.pk))
    )

    made = Event.objects.exclude(pk__in=before)
    assert made.exists(), name
    assert {(e.staff_id, e.recorded_by_id) for e in made} == {(tech.pk, supervisor.pk)}


def test_ac18_the_check_step_says_who_did_it(
    supervisor: User, tech: User, source: int
) -> None:
    response = client(supervisor).post(
        batch_page(source, "stage"), stage_form(step="check", staff_id=str(tech.pk))
    )

    assert "Done by tech_1." in words(response)


# --------------------------------------------------------------- roles (AC19)
@pytest.mark.parametrize("name", PAGES)
@pytest.mark.parametrize("person", NOT_WORKERS)
def test_ac19_read_only_and_no_role_get_the_403_page_and_nothing_changes(
    person: str, name: str, source: int, request: pytest.FixtureRequest
) -> None:
    before = written()

    who = client(request.getfixturevalue(person))
    assert who.get(batch_page(source, name)).status_code == 403
    assert who.post(batch_page(source, name), FORMS[name]()).status_code == 403

    assert written() == before


@pytest.mark.parametrize("name", PAGES)
@pytest.mark.parametrize("person", WORKERS)
def test_ac19_every_worker_may_open_the_pages(
    person: str, name: str, source: int, request: pytest.FixtureRequest
) -> None:
    response = client(request.getfixturevalue(person)).get(batch_page(source, name))

    assert response.status_code == 200


@pytest.mark.parametrize("name", PAGES)
def test_s5_1_an_unknown_batch_is_404(tech_client: Client, name: str) -> None:
    assert tech_client.get(batch_page(999_999, name)).status_code == 404


@pytest.mark.parametrize("person", NOT_WORKERS)
def test_ac19_read_only_and_no_role_see_no_buttons(
    person: str, source: int, request: pytest.FixtureRequest
) -> None:
    found = links(client(request.getfixturevalue(person)).get(batch_page(source)))

    assert not {batch_page(source, "stage"), batch_page(source, "transfer")} & found


# ---------------------------------------------------- buttons (§5.1, AC16)
def test_ac16_an_open_batch_offers_both_pages_one_tap_away(
    tech_client: Client, source: int
) -> None:
    found = links(tech_client.get(batch_page(source)))

    assert {batch_page(source, "stage"), batch_page(source, "transfer")} <= found


def test_s5_1_a_batch_at_zero_offers_no_transfer(
    tech: User, tech_client: Client, source: int
) -> None:
    log(tech, source, "out", qty_out=24)

    found = links(tech_client.get(batch_page(source)))

    assert batch_page(source, "transfer") not in found
    assert batch_page(source, "stage") in found


def test_s5_1_a_quarantined_batch_offers_neither(
    tech: User, tech_client: Client, source: int
) -> None:
    held = quarantined(tech, source, 4)

    found = links(tech_client.get(batch_page(held)))

    assert not {batch_page(held, "stage"), batch_page(held, "transfer")} & found


def test_s5_1_a_closed_batch_offers_neither(
    tech: User, tech_client: Client, source: int
) -> None:
    log(tech, source, "out", qty_out=24)
    close(uuid.uuid4(), tech, source)

    found = links(tech_client.get(batch_page(source)))

    assert not {batch_page(source, "stage"), batch_page(source, "transfer")} & found


def test_s5_1_a_seed_lot_offers_transfer_but_not_change_stage(
    tech_client: Client, seed_lot: int
) -> None:
    found = links(tech_client.get(batch_page(seed_lot)))

    assert batch_page(seed_lot, "transfer") in found
    assert batch_page(seed_lot, "stage") not in found


# -------------------------------------------------------- F12: no Correct button
def test_f12_a_stage_change_row_has_no_correct_button(
    tech: User, supervisor: User, source: int
) -> None:
    client(tech).post(batch_page(source, "stage"), stage_form())
    event = Event.objects.get(batch_id=source, action="stage_change")

    response = client(supervisor).get(batch_page(source))

    assert f"/events/{event.pk}/correct/" not in links(response)


def test_f12_a_release_row_has_no_correct_button(
    tech: User, supervisor: User, source: int
) -> None:
    from cucumber.events.subculture import release

    held = quarantined(tech, source, 4)
    release(uuid.uuid4(), tech, held)
    event = Event.objects.get(batch_id=held, action="release")

    response = client(supervisor).get(batch_page(held))

    assert f"/events/{event.pk}/correct/" not in links(response)


# --------------------------------------------------- history and facts (AC20)
def test_ac20_a_new_batch_s_first_row_says_transfer_of_its_source(
    tech_client: Client, source: int
) -> None:
    tech_client.post(batch_page(source, "transfer"), transfer_form())
    new = Batch.objects.get(parent_batch_id=source)

    response = tech_client.get(batch_page(new.pk))

    assert "Transfer of PHL004 · B001" in history(response)
    assert batch_page(source) in links(response)


def test_ac20_the_source_row_names_the_batch_it_went_to(
    tech_client: Client, source: int
) -> None:
    tech_client.post(batch_page(source, "transfer"), transfer_form())

    assert "to PHL004 · B002 (Nursery)" in history(tech_client.get(batch_page(source)))


def test_ac20_an_existing_destination_s_row_names_where_it_came_from(
    tech_client: Client, source: int, nursery: int
) -> None:
    tech_client.post(
        batch_page(source, "transfer"),
        transfer_form(into="existing", destination=str(nursery)),
    )

    assert "from PHL004 · B001 (Lab)" in history(tech_client.get(batch_page(nursery)))


def test_ac20_the_source_lists_its_new_batch_as_a_child(
    tech_client: Client, source: int
) -> None:
    tech_client.post(batch_page(source, "transfer"), transfer_form())
    new = Batch.objects.get(parent_batch_id=source)

    assert batch_page(new.pk) in links(tech_client.get(batch_page(source)))


def test_ac20_a_stage_change_row_shows_its_stage_and_note(
    tech_client: Client, source: int
) -> None:
    tech_client.post(batch_page(source, "stage"), stage_form(note="hardened off"))

    shown = history(tech_client.get(batch_page(source)))

    assert "A1" in shown and "hardened off" in shown


def test_ac20_the_batch_page_query_count_does_not_grow_with_transfers(
    tech: User, tech_client: Client, source: int
) -> None:
    """Review D-L2: the other side of every transfer is read in one query."""
    tech_client.post(batch_page(source, "transfer"), transfer_form(qty="1"))
    with CaptureQueriesContext(connection) as one:
        tech_client.get(batch_page(source))
    for _ in range(9):
        tech_client.post(batch_page(source, "transfer"), transfer_form(qty="1"))

    with CaptureQueriesContext(connection) as ten:
        tech_client.get(batch_page(source))

    assert len(ten) == len(one)
