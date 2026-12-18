"""U1.5 AC13–AC17, AC19, F6, F8, design §5: the Subculture, Quarantine and
Release pages, their batch-page buttons and the history's words.

Contracts G2 fixed (where §5 left them open):

- Pages `/batches/<id>/subculture/`, `/batches/<id>/quarantine/`,
  `/batches/<id>/release/`, steps `check`, `save`, `change` as the log pages.
- Subculture posts `taken`, `children`, `per_child`, `count_unit`,
  `container_type`, `media_code`, `stage`, `thrown`, `thrown_reason`, `kept`,
  `note`, `date`, `operation_id`, `step`; Quarantine `qty`, `note`, `date`,
  `operation_id`, `step`; Release `note`, `date`, `operation_id`, `step`.
  "Done by" is `staff_id` on all three, for a Supervisor or Admin only.
- Subculture and Quarantine land on the parent's page; Release on the batch's.

The parent is `fix_batch`, PHL004 · B001: 12 vessels in Magenta boxes, Lab
at P2. A quarantined batch is made with `save_operation` (it exists), so the
Release tests are red only for the Release page.

Red until G3: none of these pages exists.
"""

import re
import uuid

import pytest
from django.contrib.auth.models import User
from django.test import Client

from cucumber.accounts.tests.helpers import Response, redirect_target, text
from cucumber.batches.models import Batch
from cucumber.batches.tests.conftest import (
    NOT_WORKERS,
    WORKERS,
    started_old_mg,
)
from cucumber.batches.tests.fixes import client, said, written
from cucumber.batches.tests.test_batch_pages import (
    HTMX,
    batch_page,
    field_names,
    links,
    split_form,
    words,
)
from cucumber.core.dates import bangkok_today
from cucumber.core.tests.stock import intake_into_new_batch, live_count
from cucumber.events.models import Event
from cucumber.events.tests.test_subculture_services import quarantined

pytestmark = pytest.mark.django_db

PAGES = ["subculture", "quarantine", "release"]
BASE = {"note", "date", "operation_id", "step"}
FIELDS = {
    "subculture": BASE
    | {"taken", "children", "per_child", "count_unit", "container_type"}
    | {"media_code", "stage", "thrown", "thrown_reason", "kept"}
    | {"plants_per_vessel"},  # U5.8b F6
    "quarantine": BASE | {"qty"},
    "release": BASE,
}
LABELS = {"subculture": "Subculture", "quarantine": "Quarantine", "release": "Release"}


# ------------------------------------------------------------------ helpers
def sub_form(**overrides: object) -> dict[str, object]:
    """6 vessels taken: 4 used into 5 × 3 plants, 1 thrown away, 1 kept."""
    return {
        "operation_id": str(uuid.uuid4()),
        "step": "save",
        "taken": "6",
        "children": "5",
        "per_child": "3",
        "count_unit": "plant",
        "container_type": "jar",
        "media_code": "M001",
        "stage": "P1",
        "thrown": "1",
        "thrown_reason": "contamination_fungal",
        "kept": "1",
        "note": "",
        "date": bangkok_today().isoformat(),
        **overrides,
    }


def quarantine_form(qty: object = 1, **overrides: object) -> dict[str, object]:
    return {
        "operation_id": str(uuid.uuid4()),
        "step": "save",
        "qty": str(qty),
        "note": "",
        "date": bangkok_today().isoformat(),
        **overrides,
    }


def release_form(**overrides: object) -> dict[str, object]:
    return {
        "operation_id": str(uuid.uuid4()),
        "step": "save",
        "note": "",
        "date": bangkok_today().isoformat(),
        **overrides,
    }


FORMS = {"subculture": sub_form, "quarantine": quarantine_form}
FORMS |= {"release": release_form}


def options(response: Response, name: str) -> list[str]:
    """The values a `<select>` or radio group named `name` offers."""
    page = text(response)
    radios = re.findall(rf'<input[^>]*name="{name}"[^>]*value="([^"]*)"', page)
    if radios:
        return radios
    found = re.search(rf'<select[^>]*name="{name}".*?</select>', page, re.S)
    assert found, f"no field {name}"
    return re.findall(r'<option[^>]*value="([^"]*)"', found.group(0))


def selected(response: Response, name: str) -> list[str]:
    found = re.search(rf'<select[^>]*name="{name}".*?</select>', text(response), re.S)
    assert found, f"no field {name}"
    return re.findall(r'<option[^>]*value="([^"]*)"[^>]*selected', found.group(0))


def page_for(name: str, tech: User, batch: int) -> str:
    """Release works on a quarantined batch; the others on `batch`."""
    target = quarantined(tech, batch) if name == "release" else batch
    return batch_page(target, name)


@pytest.fixture
def tech_client(tech: User) -> Client:
    return client(tech)


@pytest.fixture
def held(tech: User, fix_batch: int) -> int:
    """PHL004 · B002: 1 vessel in quarantine, from PHL004 · B001."""
    return quarantined(tech, fix_batch)


@pytest.fixture
def seed_lot(tech: User, fix_plant: int) -> int:
    """PHL004 · B001: a Lab seed lot of 400 mg at S0."""
    return started_old_mg(
        tech,
        fix_plant,
        stage_code="S0",
        plants_per_vessel=None,
        qty=400,
    )


# --------------------------------------------------- the Subculture page (§5.2)
def test_s5_2_the_subculture_page_asks_for_its_fields(
    tech_client: Client, fix_batch: int
) -> None:
    response = tech_client.get(batch_page(fix_batch, "subculture"))

    assert response.status_code == 200
    assert "no-store" in response["Cache-Control"]
    assert field_names(response) == FIELDS["subculture"]
    shown = words(response)
    assert "PHL004 · B001" in shown
    assert "Units taken (vessels)" in shown


def test_ac19_a_seed_lot_s_page_counts_in_its_unit_with_no_starting_stage(
    tech: User, seed_lot: int
) -> None:
    response = client(tech).get(batch_page(seed_lot, "subculture"))

    assert "Units taken (mg)" in words(response)
    assert selected(response, "stage") == []
    assert "S0" not in options(response, "stage")


def test_ac19_another_parent_s_page_starts_on_its_own_stage(
    tech_client: Client, fix_batch: int
) -> None:
    response = tech_client.get(batch_page(fix_batch, "subculture"))

    assert selected(response, "stage") == ["P2"]
    assert "S0" not in options(response, "stage")


def test_f4_new_batches_count_plants_or_vessels(
    tech_client: Client, fix_batch: int
) -> None:
    response = tech_client.get(batch_page(fix_batch, "subculture"))

    assert sorted(options(response, "count_unit")) == ["plant", "vessel"]


def test_s5_2_the_reason_list_holds_only_contamination_reasons(
    tech_client: Client, fix_batch: int
) -> None:
    page = text(tech_client.get(batch_page(fix_batch, "subculture")))

    assert 'value="contamination_fungal"' in page
    assert 'value="out_given_away"' not in page


# ------------------------------------------------------ check step (AC14, §5.3)
def test_ac14_the_check_step_says_what_will_be_saved_and_saves_nothing(
    tech_client: Client, fix_batch: int
) -> None:
    before = written()

    response = tech_client.post(
        batch_page(fix_batch, "subculture"), sub_form(step="check")
    )

    assert response.status_code == 200
    shown = words(response)
    assert "6 vessels taken: 4 used, 1 thrown away (Fungal), 1 kept." in shown
    assert "PHL004 · B001 will hold 6 vessels (now 12)." in shown
    assert "5 new batches" in shown and "3 plants each" in shown
    assert "1 vessel goes into quarantine as a new batch." in shown
    assert "Save" in shown and "Change" in shown
    assert written() == before


def test_ac14_change_sends_the_form_alone_to_htmx(
    tech_client: Client, fix_batch: int
) -> None:
    response = tech_client.post(
        batch_page(fix_batch, "subculture"), sub_form(step="change"), headers=HTMX
    )

    assert response.status_code == 200
    assert text(response).lstrip().startswith("<form")
    assert "<html" not in text(response)


# ---------------------------------------------------------------- saving (§5.3)
def test_s5_3_saving_lands_on_the_parent_with_the_done_words(
    tech_client: Client, fix_batch: int
) -> None:
    response = tech_client.post(
        batch_page(fix_batch, "subculture"), sub_form(), follow=True
    )

    assert response.redirect_chain[-1][0] == batch_page(fix_batch)
    assert (
        "Subculture saved. PHL004 · B002–B006 made; B007 in quarantine."
        " PHL004 · B001 holds 6 vessels."
    ) in words(response)
    assert live_count(fix_batch) == 6


def test_s5_3_an_htmx_save_is_a_204_with_hx_redirect(
    tech_client: Client, fix_batch: int
) -> None:
    response = tech_client.post(
        batch_page(fix_batch, "subculture"), sub_form(), headers=HTMX
    )

    assert response.status_code == 204
    assert redirect_target(response)[0] == batch_page(fix_batch)


def test_s5_1_a_parent_at_zero_is_offered_its_close(
    tech_client: Client, fix_batch: int
) -> None:
    form = sub_form(taken="12", thrown="0", thrown_reason="", kept="0")

    response = tech_client.post(batch_page(fix_batch, "subculture"), form, follow=True)

    assert batch_page(fix_batch, "close") in links(response)


def test_ac11_f8_a_double_tap_saves_once_and_names_the_same_batches(
    tech_client: Client, fix_batch: int
) -> None:
    form = sub_form()

    tech_client.post(batch_page(fix_batch, "subculture"), form)
    again = tech_client.post(batch_page(fix_batch, "subculture"), form, follow=True)

    assert Event.objects.filter(batch_id=fix_batch, action="subculture").count() == 1
    assert again.redirect_chain[-1][0] == batch_page(fix_batch)
    assert "PHL004 · B002–B006 made; B007 in quarantine." in words(again)
    assert live_count(fix_batch) == 6


# -------------------------------------------------- refusals under their field
@pytest.mark.parametrize(("headers", "status"), [({}, 200), (HTMX, 422)])
@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"taken": "13"}, "Only 12 vessels left."),
        ({"taken": "2"}, "Every unit taken is contaminated"),
        ({"children": "21"}, "Make 1 to 20 new batches."),
        ({"children": "0"}, "Make 1 to 20 new batches."),
        ({"media_code": ""}, "Choose a medium."),
        ({"thrown_reason": ""}, "Choose a reason."),
    ],
)
def test_ac14_a_refusal_is_said_on_the_page_and_nothing_is_saved(
    tech_client: Client,
    fix_batch: int,
    overrides: dict[str, str],
    message: str,
    headers: dict[str, str],
    status: int,
) -> None:
    before = written()

    response = tech_client.post(
        batch_page(fix_batch, "subculture"), sub_form(**overrides), headers=headers
    )

    assert response.status_code == status
    assert message in words(response)
    assert written() == before


def test_f6_a_quarantined_batch_has_no_subculture_and_a_post_is_refused(
    tech_client: Client, held: int
) -> None:
    assert batch_page(held, "subculture") not in links(
        tech_client.get(batch_page(held))
    )

    response = tech_client.post(
        batch_page(held, "subculture"),
        sub_form(taken="1", children="1", thrown="0", kept="0"),
    )

    assert said(response, "batch_quarantined")
    assert live_count(held) == 1


def test_g4_a_quarantined_batch_has_no_quarantine_button_and_a_post_is_refused(
    tech_client: Client, held: int
) -> None:
    assert batch_page(held, "quarantine") not in links(
        tech_client.get(batch_page(held))
    )

    response = tech_client.post(batch_page(held, "quarantine"), quarantine_form(1))

    assert said(response, "quarantine_already")
    assert live_count(held) == 1


def test_ac4_a_nursery_batch_s_subculture_post_is_refused(
    tech: User, fix_plant: int
) -> None:
    nursery = intake_into_new_batch(tech, fix_plant, 12)

    response = client(tech).post(
        batch_page(nursery, "subculture"), sub_form(thrown="0", kept="0")
    )

    assert said(response, "subculture_lab_only")
    assert live_count(nursery) == 12


# ----------------------------------------------------- Quarantine page (§5.4)
def test_s5_4_the_quarantine_page_asks_for_its_fields(
    tech_client: Client, fix_batch: int
) -> None:
    response = tech_client.get(batch_page(fix_batch, "quarantine"))

    assert response.status_code == 200
    assert "no-store" in response["Cache-Control"]
    assert field_names(response) == FIELDS["quarantine"]


def test_s5_4_the_quarantine_check_step_says_what_moves(
    tech_client: Client, fix_batch: int
) -> None:
    before = written()

    response = tech_client.post(
        batch_page(fix_batch, "quarantine"), quarantine_form(step="check")
    )

    shown = words(response)
    assert (
        "1 vessel moves from PHL004 · B001 into a new quarantined batch."
        " PHL004 · B001 will hold 11 vessels."
    ) in shown
    assert written() == before


def test_s5_4_a_quarantine_saves_and_says_the_new_batch(
    tech_client: Client, fix_batch: int
) -> None:
    response = tech_client.post(
        batch_page(fix_batch, "quarantine"), quarantine_form(), follow=True
    )

    assert "PHL004 · B002 is in quarantine." in words(response)
    assert live_count(fix_batch) == 11
    assert Batch.objects.get(parent_batch_id=fix_batch).quarantined


@pytest.mark.parametrize(("headers", "status"), [({}, 200), (HTMX, 422)])
def test_s5_4_quarantining_too_many_is_only_n_left(
    tech_client: Client, fix_batch: int, headers: dict[str, str], status: int
) -> None:
    before = written()

    response = tech_client.post(
        batch_page(fix_batch, "quarantine"), quarantine_form(13), headers=headers
    )

    assert response.status_code == status
    assert "Only 12 vessels left." in words(response)
    assert written() == before


# -------------------------------------------------------- Release page (AC18)
def test_ac18_the_release_page_asks_for_its_fields(
    tech_client: Client, held: int
) -> None:
    response = tech_client.get(batch_page(held, "release"))

    assert response.status_code == 200
    assert field_names(response) == FIELDS["release"]


def test_ac18_the_release_check_step_says_the_count_stays(
    tech_client: Client, held: int
) -> None:
    before = written()

    response = tech_client.post(batch_page(held, "release"), release_form(step="check"))

    assert (
        "PHL004 · B002 will no longer be in quarantine. Its count stays 1 vessel."
    ) in words(response)
    assert written() == before


def test_ac18_a_release_saves_and_lands_on_the_batch(
    tech_client: Client, held: int
) -> None:
    response = tech_client.post(
        batch_page(held, "release"), release_form(), follow=True
    )

    assert response.redirect_chain[-1][0] == batch_page(held)
    assert "PHL004 · B002 released." in words(response)
    assert not Batch.objects.get(pk=held).quarantined
    assert live_count(held) == 1


def test_ac18_releasing_a_batch_not_in_quarantine_is_said(
    tech_client: Client, fix_batch: int
) -> None:
    before = written()

    response = tech_client.post(batch_page(fix_batch, "release"), release_form())

    assert said(response, "release_not_quarantined")
    assert written() == before


# ------------------------------------------------------ buttons (§5.1, AC13)
def test_ac13_an_open_lab_batch_offers_subculture_and_quarantine(
    tech_client: Client, fix_batch: int
) -> None:
    found = links(tech_client.get(batch_page(fix_batch)))

    assert {
        batch_page(fix_batch, "subculture"),
        batch_page(fix_batch, "quarantine"),
    } <= found
    assert batch_page(fix_batch, "release") not in found


def test_ac13_a_quarantined_batch_offers_release_not_subculture(
    tech_client: Client, held: int
) -> None:
    found = links(tech_client.get(batch_page(held)))

    assert batch_page(held, "release") in found
    assert batch_page(held, "subculture") not in found


def test_f5_a_nursery_batch_offers_quarantine_not_subculture(
    tech: User, fix_plant: int
) -> None:
    nursery = intake_into_new_batch(tech, fix_plant, 12)

    found = links(client(tech).get(batch_page(nursery)))

    assert batch_page(nursery, "quarantine") in found
    assert batch_page(nursery, "subculture") not in found


def test_s5_1_a_batch_at_zero_offers_no_quarantine(
    tech: User, tech_client: Client, fix_batch: int
) -> None:
    tech_client.post(batch_page(fix_batch, "split"), split_form(12))

    found = links(tech_client.get(batch_page(fix_batch)))

    assert batch_page(fix_batch, "quarantine") not in found
    assert batch_page(fix_batch, "subculture") not in found


@pytest.mark.parametrize("person", NOT_WORKERS)
def test_ac16_read_only_and_no_role_see_no_button(
    person: str, held: int, fix_batch: int, request: pytest.FixtureRequest
) -> None:
    who = request.getfixturevalue(person)
    shown = links(client(who).get(batch_page(fix_batch))) | links(
        client(who).get(batch_page(held))
    )

    for name in PAGES:
        assert batch_page(fix_batch, name) not in shown
        assert batch_page(held, name) not in shown


# ----------------------------------------------------------- roles (AC16)
@pytest.mark.parametrize("method", ["get", "post"])
@pytest.mark.parametrize("name", PAGES)
@pytest.mark.parametrize("person", NOT_WORKERS)
def test_ac16_read_only_and_no_role_get_the_403_page_and_nothing_changes(
    person: str,
    name: str,
    method: str,
    tech: User,
    fix_batch: int,
    request: pytest.FixtureRequest,
) -> None:
    address = page_for(name, tech, fix_batch)
    before = written()
    who = client(request.getfixturevalue(person))

    if method == "get":
        response = who.get(address)
    else:
        response = who.post(address, FORMS[name]())

    assert response.status_code == 403
    assert written() == before


@pytest.mark.parametrize("name", PAGES)
@pytest.mark.parametrize("person", WORKERS)
def test_ac16_every_worker_may_open_the_three_pages(
    person: str, name: str, tech: User, fix_batch: int, request: pytest.FixtureRequest
) -> None:
    address = page_for(name, tech, fix_batch)

    response = client(request.getfixturevalue(person)).get(address)

    assert response.status_code == 200
    assert LABELS[name] in words(response)


@pytest.mark.parametrize("name", PAGES)
def test_s5_1_an_unknown_batch_is_404(tech_client: Client, name: str) -> None:
    assert tech_client.get(batch_page(999_999, name)).status_code == 404


# ---------------------------------------------------------- Done by (AC15)
@pytest.mark.parametrize("name", PAGES)
@pytest.mark.parametrize("person", ["supervisor", "admin"])
def test_ac15_a_reviewer_sees_done_by_on_the_three_pages(
    person: str, name: str, tech: User, fix_batch: int, request: pytest.FixtureRequest
) -> None:
    response = client(request.getfixturevalue(person)).get(
        page_for(name, tech, fix_batch)
    )

    assert "staff_id" in field_names(response)


@pytest.mark.parametrize("name", PAGES)
def test_ac15_a_tech_has_no_done_by_field(
    name: str, tech: User, fix_batch: int
) -> None:
    response = client(tech).get(page_for(name, tech, fix_batch))

    assert response.status_code == 200
    assert "staff_id" not in field_names(response)


@pytest.mark.parametrize("name", PAGES)
def test_ac15_a_supervisor_saves_work_done_by_a_tech(
    name: str, supervisor: User, tech: User, fix_batch: int
) -> None:
    address = page_for(name, tech, fix_batch)
    before = set(Event.objects.values_list("pk", flat=True))

    client(supervisor).post(address, FORMS[name](staff_id=str(tech.pk)))

    made = Event.objects.exclude(pk__in=before)
    assert made.exists(), name
    assert {(e.staff_id, e.recorded_by_id) for e in made} == {(tech.pk, supervisor.pk)}


def test_ac15_the_check_step_says_who_did_it(
    supervisor: User, tech: User, fix_batch: int
) -> None:
    form = sub_form(step="check", staff_id=str(tech.pk))

    response = client(supervisor).post(batch_page(fix_batch, "subculture"), form)

    assert "Done by tech_1." in words(response)


# --------------------------------------------------- history and facts (AC17)
def history(response: Response) -> str:
    shown = words(response)
    return shown[shown.index("History") :]


def test_ac17_a_child_s_history_says_subculture_of_its_parent(
    tech_client: Client, fix_batch: int
) -> None:
    tech_client.post(batch_page(fix_batch, "subculture"), sub_form())
    child = Batch.objects.filter(parent_batch_id=fix_batch, origin="subculture").first()
    assert child is not None

    response = tech_client.get(batch_page(child.pk))

    assert "Subculture of PHL004 · B001" in history(response)
    assert batch_page(fix_batch) in links(response)


def test_ac17_a_quarantine_child_s_history_says_quarantine_of(
    tech_client: Client, held: int
) -> None:
    response = tech_client.get(batch_page(held))

    assert "Quarantine of PHL004 · B001" in history(response)


def test_s5_6_a_split_child_s_history_says_split_of(
    tech_client: Client, fix_batch: int
) -> None:
    tech_client.post(batch_page(fix_batch, "split"), split_form(4))
    child = Batch.objects.get(parent_batch_id=fix_batch)

    assert "Split of PHL004 · B001" in history(tech_client.get(batch_page(child.pk)))


def test_ac17_the_parent_lists_its_children(
    tech_client: Client, fix_batch: int
) -> None:
    tech_client.post(batch_page(fix_batch, "subculture"), sub_form())

    found = links(tech_client.get(batch_page(fix_batch)))

    children = Batch.objects.filter(parent_batch_id=fix_batch)
    assert children.count() == 6  # 5 from the subculture, 1 in quarantine
    for child in children:
        assert batch_page(child.pk) in found


def test_s5_6_a_row_with_a_medium_shows_it(tech_client: Client, fix_batch: int) -> None:
    tech_client.post(
        batch_page(fix_batch, "subculture"), sub_form(note="jar 4 cracked")
    )

    assert "M001 · jar 4 cracked" in history(tech_client.get(batch_page(fix_batch)))


def test_s5_6_a_quarantined_batch_says_so_in_its_facts(
    tech_client: Client, held: int
) -> None:
    shown = words(tech_client.get(batch_page(held)))

    assert "Quarantined" in shown[: shown.index("History")]


def test_s5_6_a_batch_not_in_quarantine_doesn_t_say_so(
    tech_client: Client, fix_batch: int
) -> None:
    shown = words(tech_client.get(batch_page(fix_batch)))

    assert "Quarantined" not in shown[: shown.index("History")]
