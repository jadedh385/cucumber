"""U1.3 AC13–AC20, AC22, design §5, §8, §10: the batch pages.

The plant page lists its batches and offers Start; a batch page shows its
facts, history and buttons; Start has a check step; Split, Close and Reopen
are confirm pages; Supervisors and Admins see the empty-but-open list. Done
is 302 (plain) or 204 with `HX-Redirect` (HTMX) and a message; a refusal is
200 with the page or 422 with the form; a role not allowed gets the 403 page.

Contracts G2 fixed (where §5 and §10 left them open): the form fields are
`location`, `stage`, `count_unit`, `container_type`, `qty`,
`plants_per_vessel`, `date` (Start), `qty`, `note`, `date` (Split), `date`
(Close), `reason_code`, `note` (Reopen), each with `operation_id`, and Start's
`step` (`check` or `save`); a done Split lands on the parent's page, or on
its Close page when the parent is at 0; a disabled Close is not a link; the
Close page reads "Close X? It is at 0." on a direct visit, and after a split
to 0 the redirect goes to the bare `/close/` address with "X is at 0. Close
it?" as the page's message.

Red until G3: none of these pages exists yet.
"""

import html
import re
import uuid

import pytest
from django.contrib.auth.models import User
from django.test import Client

from cucumber.accounts.tests.helpers import Response, redirect_target, text
from cucumber.batches.models import Batch
from cucumber.batches.tests.conftest import (
    NOT_WORKERS,
    VOID_REASON,
    WORKERS,
    batch_of,
    close_event_of,
    started,
    written,
)
from cucumber.core.dates import bangkok_today
from cucumber.core.tests.stock import days_ago, intake_into_new_batch, live_count
from cucumber.events.services import close, split, void
from cucumber.events.tests.test_event_permissions import saved_ago
from cucumber.ids.formats import plant_id
from cucumber.plants.tests.conftest import OUTSIDE_THE_WINDOW, plant_in

pytestmark = pytest.mark.django_db

HTMX = {"HX-Request": "true"}
NOTE = "pre-order for Kim"
START_FIELDS = {
    "location",
    "stage",
    "count_unit",
    "container_type",
    "qty",
    "plants_per_vessel",
    "media_code",  # U1.7 AC17
    "date",
    "operation_id",
    "step",
}


# ------------------------------------------------------------------ helpers
def client_of(who: User) -> Client:
    client = Client()
    client.force_login(who)
    return client


def words(response: Response) -> str:
    """The page's text without tags, spaces collapsed."""
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", text(response))).split())


def field_names(response: Response) -> set[str]:
    found = re.findall(
        r'<(?:input|select|textarea)[^>]*name="([a-z_]+)"', text(response)
    )
    return set(found) - {"csrfmiddlewaretoken", "q"}


def links(response: Response) -> set[str]:
    return set(re.findall(r'<a\b[^>]*href="([^"]*)"', text(response)))


def start_page(plant: int) -> str:
    return f"/plants/{plant}/batches/new/"


def batch_page(batch: int, action: str = "") -> str:
    return f"/batches/{batch}/" + (f"{action}/" if action else "")


EMPTY = "/batches/empty/"


def start_form(**overrides: object) -> dict[str, object]:
    """A valid Start post: 12 vessels in Magenta boxes in the Lab at P2, on M001."""
    return {
        "operation_id": str(uuid.uuid4()),
        "step": "save",
        "location": "lab",
        "stage": "P2",
        "count_unit": "vessel",
        "container_type": "magenta_box",
        "qty": "12",
        "plants_per_vessel": "5",
        "media_code": "M001",
        "date": bangkok_today().isoformat(),
        **overrides,
    }


def split_form(qty: int, note: str = NOTE) -> dict[str, object]:
    return {
        "operation_id": str(uuid.uuid4()),
        "qty": str(qty),
        "note": note,
        "date": bangkok_today().isoformat(),
    }


def close_form() -> dict[str, object]:
    return {"operation_id": str(uuid.uuid4()), "date": bangkok_today().isoformat()}


def reopen_form() -> dict[str, object]:
    return {
        "operation_id": str(uuid.uuid4()),
        "reason_code": VOID_REASON,
        "note": "closed the wrong one",
    }


@pytest.fixture
def held(user: int) -> int:
    """A Portfolio plant, PHL004, so its batches read `PHL004 · Bnnn`."""
    return plant_in("portfolio", user, sku="PHL004")


@pytest.fixture
def tech_client(tech: User) -> Client:
    return client_of(tech)


@pytest.fixture
def batch(tech: User, held: int) -> int:
    """PHL004 · B001: 12 vessels, Magenta box, about 5 plants each, Lab at P2."""
    return started(tech, held)


def emptied(tech: User, batch: int) -> None:
    split(uuid.uuid4(), tech, batch, live_count(batch), NOTE)


# ------------------------------------------------- the plant page (§5.1)
def test_s5_1_the_plant_page_lists_its_batches_open_first(
    tech: User, tech_client: Client, held: int, batch: int
) -> None:
    second = started(tech, held, qty=3, plants_per_vessel=None)
    emptied(tech, second)
    close(uuid.uuid4(), tech, second)

    shown = words(tech_client.get(f"/plants/{held}/?batches=all"))

    assert "Batches" in shown
    shown = shown[shown.index("Show only open batches") :]  # after the Lines table
    assert shown.index("PHL004 · B001") < shown.index("PHL004 · B002")
    assert "PHL004 · B003" in shown  # the split's child, open
    assert shown.index("PHL004 · B003") < shown.index("PHL004 · B002")
    assert batch_page(batch) in links(tech_client.get(f"/plants/{held}/"))


def test_uf4_the_plant_page_shows_open_batches_only_by_default(
    tech: User, tech_client: Client, held: int, batch: int
) -> None:
    closed = started(tech, held, qty=3, plants_per_vessel=None)
    emptied(tech, closed)
    close(uuid.uuid4(), tech, closed)

    response = tech_client.get(f"/plants/{held}/")

    assert batch_page(batch) in links(response)
    assert batch_page(closed) not in links(response)
    assert "?batches=all" in links(response)


def test_uf4_the_toggle_shows_all_and_links_back_to_open_only(
    tech: User, tech_client: Client, held: int, batch: int
) -> None:
    closed = started(tech, held, qty=3, plants_per_vessel=None)
    emptied(tech, closed)
    close(uuid.uuid4(), tech, closed)

    response = tech_client.get(f"/plants/{held}/?batches=all")

    assert batch_page(closed) in links(response)
    assert "?" in links(response)  # a bare "?" is this page without the filter
    assert "?batches=all" not in links(response)


def test_uf4_no_open_batch_says_so_and_still_offers_the_link(
    tech_client: Client, held: int
) -> None:
    response = tech_client.get(f"/plants/{held}/")

    assert "No open batches." in words(response)
    assert "?batches=all" in links(response)


def test_s5_1_a_plant_without_batches_says_so(tech_client: Client, held: int) -> None:
    assert "No batches yet." in words(tech_client.get(f"/plants/{held}/?batches=all"))


@pytest.mark.parametrize("status", ["candidate", "collection", "portfolio"])
def test_s5_1_a_worker_may_start_a_batch_on_a_plant_that_can_take_one(
    tech_client: Client, user: int, status: str
) -> None:
    plant = plant_in(status, user)

    assert start_page(plant) in links(tech_client.get(f"/plants/{plant}/"))


@pytest.mark.parametrize("status", ["retired", "voided"])
def test_s5_1_no_start_on_a_retired_or_voided_plant(
    tech_client: Client, user: int, status: str
) -> None:
    plant = plant_in(status, user)

    assert start_page(plant) not in links(tech_client.get(f"/plants/{plant}/"))


def test_ac20_read_only_gets_no_start_button(read_only: User, held: int) -> None:
    response = client_of(read_only).get(f"/plants/{held}/")

    assert response.status_code == 200
    assert start_page(held) not in links(response)


# ------------------------------------------------------- Start (§5.3, AC22)
def test_s5_3_the_start_page_asks_for_everything(
    tech_client: Client, held: int
) -> None:
    response = tech_client.get(start_page(held))

    assert response.status_code == 200
    assert "no-store" in response["Cache-Control"]
    assert field_names(response) == START_FIELDS
    tags = re.findall(r"<input\b[^>]*>", text(response))
    radios = [
        re.search(r'value="([a-z]+)"', tag)[1]  # type: ignore[index]
        for tag in tags
        if 'name="count_unit"' in tag
    ]
    assert sorted(radios) == ["plant", "seed", "vessel"]  # U5.10 F2: no mg


def test_ac10_the_start_page_says_which_unit_a_seed_lot_uses(
    tech_client: Client, held: int
) -> None:
    shown = words(tech_client.get(start_page(held)))

    assert "Seed lots at S0: seed if counted one by one, vessel if too small" in shown
    assert "mg" not in shown.replace("Seed lots", "")  # U5.10 F3
    assert "Needed in the Lab" in shown
    assert "Only for vessels" in shown


def test_ac22_the_check_step_shows_what_will_be_saved_and_saves_nothing(
    tech_client: Client, held: int
) -> None:
    response = tech_client.post(start_page(held), start_form(step="check"))

    assert response.status_code == 200
    shown = words(response)
    assert "PHL004 · B001 will start in the Lab at P2 with 12 vessels" in shown
    assert "about 5 plants each" in shown
    assert "Save" in shown and "Change" in shown
    assert written() == (0, 0)


def test_q3_the_check_step_says_a_candidate_becomes_collection(
    tech_client: Client, user: int
) -> None:
    plant = plant_in("candidate", user)

    response = tech_client.post(start_page(plant), start_form(step="check"))

    assert f"{plant_id(plant)} becomes Collection." in words(response)


def test_g4_the_check_step_refuses_a_candidate_with_no_source(
    tech_client: Client, user: int
) -> None:
    plant = plant_in("candidate", user, source=None)

    response = tech_client.post(start_page(plant), start_form(step="check"))

    assert "Say where" in words(response)
    assert 'value="save"' not in text(response)


def test_g4_the_check_step_posts_step_only_from_its_buttons(
    tech_client: Client, held: int
) -> None:
    response = tech_client.post(start_page(held), start_form(step="check"))

    assert len(re.findall(r'name="step"', text(response))) == 2  # Save, Change


def test_g4_an_estimate_far_too_large_is_a_message_not_a_500(
    tech_client: Client, held: int
) -> None:
    response = tech_client.post(
        start_page(held), start_form(plants_per_vessel="3000000000", step="check")
    )

    assert response.status_code == 200
    assert "Plants per vessel is only for" in words(response)


def test_s5_3_saving_lands_on_the_batch_page_with_the_done_words(
    tech_client: Client, held: int
) -> None:
    response = tech_client.post(start_page(held), start_form(), follow=True)

    [made] = batch_ids_of(held)
    assert response.redirect_chain[-1][0] == batch_page(made)
    assert "PHL004 · B001 started with 12 vessels." in words(response)


def test_q3_a_candidate_s_done_words_say_it_is_now_collection(
    tech_client: Client, user: int
) -> None:
    plant = plant_in("candidate", user)

    response = tech_client.post(start_page(plant), start_form(), follow=True)

    label = plant_id(plant)
    assert f"{label} · B001 started with 12 vessels. {label} is now Collection." in (
        words(response)
    )


def test_s5_8_an_htmx_start_is_a_204_with_hx_redirect(
    tech_client: Client, held: int
) -> None:
    response = tech_client.post(start_page(held), start_form(), headers=HTMX)

    assert response.status_code == 204
    [made] = batch_ids_of(held)
    assert redirect_target(response)[0] == batch_page(made)


def test_g5_change_on_the_check_step_sends_the_form_alone_to_htmx(
    tech_client: Client, held: int
) -> None:
    """UAT step 3: Change nested the whole page inside the form."""
    form = start_form(step="change")

    htmx = tech_client.post(start_page(held), form, headers=HTMX)
    plain = tech_client.post(start_page(held), form)

    assert htmx.status_code == plain.status_code == 200
    assert text(htmx).lstrip().startswith("<form")
    assert "<html" not in text(htmx)
    assert "<html" in text(plain)
    assert written() == (0, 0)


def test_ac6_a_double_tap_on_save_starts_one_batch(
    tech_client: Client, held: int
) -> None:
    form = start_form()

    tech_client.post(start_page(held), form)
    again = tech_client.post(start_page(held), form, follow=True)

    assert written() == (1, 1)
    [made] = batch_ids_of(held)
    assert again.redirect_chain[-1][0] == batch_page(made)


@pytest.mark.parametrize(("headers", "status"), [({}, 200), (HTMX, 422)])
def test_ac1_a_lab_batch_without_a_stage_is_said_under_stage(
    tech_client: Client, held: int, headers: dict[str, str], status: int
) -> None:
    response = tech_client.post(start_page(held), start_form(stage=""), headers=headers)

    assert response.status_code == status
    assert "Batches in the Lab need a stage." in words(response)
    assert 'value="12"' in text(response)  # the answers are kept
    assert written() == (0, 0)


def test_s8_an_estimate_on_a_plant_batch_is_said(
    tech_client: Client, held: int
) -> None:
    response = tech_client.post(start_page(held), start_form(count_unit="plant"))

    assert (
        "Plants per vessel is only for batches counted in vessels, from 1 to 10,000."
        in words(response)
    )
    assert written() == (0, 0)


def test_u5_10_f2_a_posted_mg_start_is_not_saved(
    tech_client: Client, held: int
) -> None:
    """The radio is gone; a hand-made POST still cannot start an mg batch."""
    seeds = start_form(stage="S0", count_unit="mg", plants_per_vessel="", media_code="")

    response = tech_client.post(start_page(held), seeds)

    assert response.status_code == 200  # the form again, not a redirect
    assert Batch.objects.count() == 0


def estimate_tag(response: Response) -> str:
    [tag] = re.findall(r'<input\b[^>]*name="plants_per_vessel"[^>]*>', text(response))
    return str(tag)


def test_g5_the_estimate_is_greyed_out_until_the_unit_is_vessel(
    tech_client: Client, held: int
) -> None:
    fresh = tech_client.get(start_page(held))
    refused = tech_client.post(
        start_page(held), start_form(count_unit="seed"), headers=HTMX
    )
    vessel = tech_client.post(start_page(held), start_form(step="change"), headers=HTMX)

    assert " disabled" in estimate_tag(fresh)
    assert " disabled" in estimate_tag(refused)
    assert " disabled" not in estimate_tag(vessel)
    assert "Only for vessels" in words(refused)


def test_g5_a_start_without_the_estimate_is_accepted_for_any_unit(
    tech_client: Client, held: int
) -> None:
    """A greyed-out field is not posted: absent means no estimate."""
    form = start_form(count_unit="plant")
    del form["plants_per_vessel"]

    response = tech_client.post(start_page(held), form)

    assert response.status_code == 302
    assert written() == (1, 1)


def test_ac2_a_retired_plant_s_start_page_says_why(
    tech_client: Client, user: int
) -> None:
    plant = plant_in("retired", user)

    response = tech_client.post(start_page(plant), start_form())

    assert f"{plant_id(plant)} is Retired, so it can't have an open batch." in words(
        response
    )
    assert written() == (0, 0)


def batch_ids_of(plant: int) -> list[int]:
    return list(
        Batch.objects.filter(plant_id=plant, origin="intake")
        .order_by("id")
        .values_list("id", flat=True)
    )


# --------------------------------------------------------- batch page (§5.2)
def test_s5_2_the_batch_page_shows_its_facts_and_history(
    tech: User, tech_client: Client, batch: int
) -> None:
    split(uuid.uuid4(), tech, batch, 4, NOTE)

    response = tech_client.get(batch_page(batch))

    assert response.status_code == 200
    assert "no-store" in response["Cache-Control"]
    shown = words(response)
    for fact in ["PHL004 · B001", "8 vessels", "Magenta box", "about 5 plants each"]:
        assert fact in shown
    assert "PHL004 · B002" in shown  # its child
    history = shown[shown.index("History") :]
    assert history.index("Split") < history.index("Intake")  # newest first
    assert NOTE in shown


def test_s5_2_read_only_sees_the_batch_page_without_buttons(
    read_only: User, batch: int
) -> None:
    response = client_of(read_only).get(batch_page(batch))

    assert response.status_code == 200
    for action in ["split", "close", "reopen"]:
        assert batch_page(batch, action) not in links(response)


def test_s5_2_an_open_batch_offers_split_and_a_disabled_close(
    tech_client: Client, batch: int
) -> None:
    response = tech_client.get(batch_page(batch))

    assert batch_page(batch, "split") in links(response)
    assert batch_page(batch, "close") not in links(response)
    assert "Still has 12" in words(response)


def test_s5_2_a_batch_at_zero_offers_close(
    tech: User, tech_client: Client, batch: int
) -> None:
    emptied(tech, batch)

    assert batch_page(batch, "close") in links(tech_client.get(batch_page(batch)))


def test_s5_2_an_unknown_batch_is_404(tech_client: Client) -> None:
    assert tech_client.get(batch_page(999_999)).status_code == 404


# ------------------------------------------------- the Reopen button (F5)
def closed_by(who: User, held: int) -> int:
    batch = intake_into_new_batch(who, held, 2)
    split(uuid.uuid4(), who, batch, 2, NOTE)
    close(uuid.uuid4(), who, batch)
    return batch


def test_f5_the_closer_may_reopen_within_ten_minutes(
    tech: User, tech_client: Client, held: int
) -> None:
    batch = closed_by(tech, held)

    assert batch_page(batch, "reopen") in links(tech_client.get(batch_page(batch)))


def test_f5_no_reopen_button_for_the_closer_after_ten_minutes(
    tech: User, tech_client: Client, held: int
) -> None:
    batch = closed_by(tech, held)
    saved_ago(close_event_of(batch), OUTSIDE_THE_WINDOW)

    response = tech_client.get(batch_page(batch))

    assert response.status_code == 200
    assert batch_page(batch, "reopen") not in links(response)


def test_f5_no_reopen_button_for_another_tech(
    tech: User, other_tech: User, held: int
) -> None:
    batch = closed_by(tech, held)

    response = client_of(other_tech).get(batch_page(batch))

    assert response.status_code == 200
    assert batch_page(batch, "reopen") not in links(response)


@pytest.mark.parametrize("person", ["supervisor", "admin"])
def test_f5_a_reviewer_may_reopen_any_time(
    tech: User, held: int, person: str, request: pytest.FixtureRequest
) -> None:
    batch = closed_by(tech, held)
    saved_ago(close_event_of(batch), OUTSIDE_THE_WINDOW)

    response = client_of(request.getfixturevalue(person)).get(batch_page(batch))

    assert batch_page(batch, "reopen") in links(response)


# -------------------------------------------------------------- Split (§5.4)
def test_s5_4_the_split_page_says_what_the_batch_has(
    tech_client: Client, batch: int
) -> None:
    response = tech_client.get(batch_page(batch, "split"))

    assert response.status_code == 200
    assert "no-store" in response["Cache-Control"]
    assert "PHL004 · B001 has 12 vessels." in words(response)
    assert field_names(response) == {"qty", "note", "date", "operation_id"}


def test_s5_4_a_split_lands_on_the_parent_with_the_done_words(
    tech_client: Client, batch: int
) -> None:
    response = tech_client.post(batch_page(batch, "split"), split_form(4), follow=True)

    assert response.redirect_chain[-1][0] == batch_page(batch)
    assert "Split 4 vessels into PHL004 · B002." in words(response)
    assert live_count(batch) == 8


def test_ac15_splitting_all_asks_to_close_the_parent(
    tech_client: Client, batch: int
) -> None:
    response = tech_client.post(batch_page(batch, "split"), split_form(12), follow=True)

    assert response.redirect_chain[-1][0] == batch_page(batch, "close")
    assert "PHL004 · B001 is at 0. Close it?" in words(response)


@pytest.mark.parametrize(("headers", "status"), [({}, 200), (HTMX, 422)])
def test_ac14_too_many_is_said_under_how_many(
    tech_client: Client, batch: int, headers: dict[str, str], status: int
) -> None:
    before = written()

    response = tech_client.post(
        batch_page(batch, "split"), split_form(13), headers=headers
    )

    assert response.status_code == status
    assert "Only 12 left." in words(response)
    assert written() == before


@pytest.mark.parametrize(
    ("qty", "words_"),
    [(0, "Split off at least 1 unit."), (-1, "Split off at least 1 unit.")],
)
def test_ac14_none_or_less_is_said(
    tech_client: Client, batch: int, qty: int, words_: str
) -> None:
    response = tech_client.post(batch_page(batch, "split"), split_form(qty))

    assert words_ in words(response)
    assert live_count(batch) == 12


def test_ac14_a_hidden_character_in_the_note_is_said(
    tech_client: Client, batch: int
) -> None:
    response = tech_client.post(
        batch_page(batch, "split"), split_form(4, note="pre-order\u200bKim")
    )

    assert (
        "This note has a hidden or control character. Remove it and try again."
        in words(response)
    )
    assert live_count(batch) == 12


def test_ac14_a_missing_note_is_said(tech_client: Client, batch: int) -> None:
    response = tech_client.post(batch_page(batch, "split"), split_form(4, note=""))

    assert "Say why these units are split off." in words(response)


def test_ac16a_a_closed_batch_s_split_page_says_it_is_not_open(
    tech: User, tech_client: Client, held: int
) -> None:
    batch = closed_by(tech, held)

    response = tech_client.post(batch_page(batch, "split"), split_form(1))

    assert response.status_code == 200
    assert "This batch is closed. Only voiding its Close can be logged on it." in words(
        response
    )
    assert batch_of(batch).status == "closed"


# -------------------------------------------------------------- Close (§5.5)
def test_s5_5_close_at_zero_asks_and_closes(
    tech: User, tech_client: Client, batch: int
) -> None:
    emptied(tech, batch)

    asked = tech_client.get(batch_page(batch, "close"))
    response = tech_client.post(batch_page(batch, "close"), close_form(), follow=True)

    assert "Close PHL004 · B001? It is at 0." in words(asked)
    assert "no-store" in asked["Cache-Control"]
    assert response.redirect_chain[-1][0] == batch_page(batch)
    assert "PHL004 · B001 closed." in words(response)
    assert batch_of(batch).status == "closed"


def test_ac17_close_above_zero_says_what_it_still_has_and_offers_no_confirm(
    tech_client: Client, batch: int
) -> None:
    response = tech_client.get(batch_page(batch, "close"))

    shown = words(response)
    assert "This batch still has 12 vessels. It can be closed only at 0." in shown
    assert response.status_code == 200
    assert "Confirm" not in shown
    assert not re.search(r"<button\b(?![^>]*disabled)", text(response))


def test_ac17_a_close_posted_above_zero_is_refused(
    tech_client: Client, batch: int
) -> None:
    response = tech_client.post(batch_page(batch, "close"), close_form())

    assert response.status_code == 200
    assert "still has 12 vessels" in words(response)
    assert batch_of(batch).status == "open"


# ------------------------------------------------------------- Reopen (§5.6)
def test_ac18_reopen_asks_and_reopens(
    tech: User, tech_client: Client, held: int
) -> None:
    batch = closed_by(tech, held)

    asked = tech_client.get(batch_page(batch, "reopen"))
    response = tech_client.post(batch_page(batch, "reopen"), reopen_form(), follow=True)

    assert "Reopen" in words(asked)
    assert field_names(asked) == {"reason_code", "note", "operation_id"}
    assert response.redirect_chain[-1][0] == batch_page(batch)
    assert "reopened." in words(response)
    assert batch_of(batch).status == "open"


def test_ac18_a_reopen_needs_a_reason(
    tech: User, tech_client: Client, held: int
) -> None:
    batch = closed_by(tech, held)

    response = tech_client.post(
        batch_page(batch, "reopen"), {**reopen_form(), "reason_code": ""}
    )

    assert "Choose a reason." in words(response)
    assert batch_of(batch).status == "closed"


def test_g4_a_double_tapped_reopen_is_not_called_not_closed(
    tech: User, tech_client: Client, held: int
) -> None:
    batch = closed_by(tech, held)
    form = reopen_form()

    tech_client.post(batch_page(batch, "reopen"), form)
    again = tech_client.post(batch_page(batch, "reopen"), form, follow=True)

    assert "This batch is not closed." not in words(again)
    assert batch_of(batch).status == "open"


def test_g4_reopening_an_open_batch_over_htmx_is_an_hx_redirect(
    tech_client: Client, batch: int
) -> None:
    response = tech_client.get(batch_page(batch, "reopen"), headers=HTMX)

    assert response.status_code == 204
    assert response.headers["HX-Redirect"] == batch_page(batch)


def test_g4_a_reopen_note_with_a_hidden_character_shows_under_the_note(
    tech: User, tech_client: Client, held: int
) -> None:
    batch = closed_by(tech, held)

    response = tech_client.post(
        batch_page(batch, "reopen"), {**reopen_form(), "note": "oops\u200bx"}
    )

    assert "hidden or control character" in words(response)
    assert batch_of(batch).status == "closed"


def test_f5_another_tech_s_reopen_is_refused(
    tech: User, other_tech: User, held: int
) -> None:
    batch = closed_by(tech, held)

    response = client_of(other_tech).post(batch_page(batch, "reopen"), reopen_form())

    assert response.status_code == 200
    assert "You can undo only entries you did or saved." in words(response)
    assert batch_of(batch).status == "closed"


# --------------------------------------------------- empty but open (§5.7)
@pytest.mark.parametrize("person", ["supervisor", "admin"])
def test_ac19_reviewers_see_the_empty_batches(
    tech: User, batch: int, person: str, request: pytest.FixtureRequest
) -> None:
    emptied(tech, batch)

    response = client_of(request.getfixturevalue(person)).get(EMPTY)

    assert response.status_code == 200
    assert "no-store" in response["Cache-Control"]
    shown = words(response)
    for fact in ["PHL004 · B001", "Pink Princess", "Lab", "P2"]:
        assert fact in shown
    assert batch_page(batch, "close") in links(response)


def test_ac19_the_oldest_empty_batch_is_listed_first(
    tech: User, supervisor: User, held: int
) -> None:
    newer = intake_into_new_batch(tech, held, 2, occurred_at=days_ago(3, 9))
    older = intake_into_new_batch(tech, held, 2, occurred_at=days_ago(5, 9))
    split(uuid.uuid4(), tech, newer, 2, NOTE, occurred_at=days_ago(2, 10))
    split(uuid.uuid4(), tech, older, 2, NOTE, occurred_at=days_ago(4, 10))

    page = text(client_of(supervisor).get(EMPTY))

    assert page.index(batch_page(older, "close")) < page.index(
        batch_page(newer, "close")
    )


def test_ac19_no_empty_batches_is_said(supervisor: User) -> None:
    assert "No empty batches are open." in words(client_of(supervisor).get(EMPTY))


@pytest.mark.parametrize("person", ["tech", "read_only", "no_role"])
def test_ac19_no_one_else_sees_the_list(
    person: str, request: pytest.FixtureRequest
) -> None:
    assert client_of(request.getfixturevalue(person)).get(EMPTY).status_code == 403


def test_ac18_a_reopened_batch_is_on_the_list(
    tech: User, supervisor: User, held: int
) -> None:
    batch = closed_by(tech, held)
    void(tech, close_event_of(batch), VOID_REASON)

    assert batch_page(batch, "close") in links(client_of(supervisor).get(EMPTY))


# --------------------------------------------------------- who may (AC20)
@pytest.mark.parametrize("person", NOT_WORKERS)
@pytest.mark.parametrize("method", ["get", "post"])
def test_ac20_read_only_and_no_role_get_the_403_page_and_nothing_changes(
    tech: User,
    held: int,
    batch: int,
    person: str,
    method: str,
    request: pytest.FixtureRequest,
) -> None:
    closed = closed_by(tech, held)
    client = client_of(request.getfixturevalue(person))
    before = written()

    for address in [
        start_page(held),
        batch_page(batch, "split"),
        batch_page(batch, "close"),
        batch_page(closed, "reopen"),
    ]:
        response = getattr(client, method)(address, {})
        assert response.status_code == 403, address

    assert written() == before


@pytest.mark.parametrize("person", WORKERS)
def test_ac20_each_worker_may_open_start_split_and_close(
    held: int, batch: int, person: str, request: pytest.FixtureRequest
) -> None:
    client = client_of(request.getfixturevalue(person))

    for address in [
        start_page(held),
        batch_page(batch, "split"),
        batch_page(batch, "close"),
    ]:
        assert client.get(address).status_code == 200, address


@pytest.mark.parametrize(
    "address",
    ["/plants/{plant}/batches/new/", "/batches/{batch}/split/", "/batches/{batch}/"],
)
def test_s10_the_wrong_method_is_405(
    tech_client: Client, held: int, batch: int, address: str
) -> None:
    response = tech_client.put(address.format(plant=held, batch=batch))

    assert response.status_code == 405


# ------------------------------------------- the plant's history (§4.2, Q3)
def test_q3_the_plant_history_says_first_batch(
    tech: User, tech_client: Client, user: int
) -> None:
    plant = plant_in("candidate", user)
    started(tech, plant)

    shown = words(tech_client.get(f"/plants/{plant}/"))

    assert "Candidate → Collection" in shown
    assert "first batch" in shown


# ---------------------- where the empty list is linked (Owner, G2 gate 1)
# No menu item: the menu stays at five. The Admin finds the list on the Admin
# page, a Supervisor on the Home page; nobody else is shown it.
def test_g2_the_admin_page_links_to_the_empty_list(admin: User) -> None:
    assert EMPTY in links(client_of(admin).get("/admin/"))


def test_g2_the_home_page_links_a_supervisor_to_the_empty_list(
    supervisor: User,
) -> None:
    assert EMPTY in links(client_of(supervisor).get("/"))


@pytest.mark.parametrize("person", ["tech", "read_only"])
def test_g2_no_one_else_is_linked_to_the_empty_list(
    person: str, request: pytest.FixtureRequest
) -> None:
    client = client_of(request.getfixturevalue(person))

    assert EMPTY not in links(client.get("/"))
