"""U1.1 AC5–AC9, AC12–AC14, design §4, §5, §9, §10: Register, plant, Correct.

The U0.10b answers: saved is 302 (plain) or 204 + `HX-Redirect` (HTMX) with
the message in the session; a refusal or the duplicates panel is 200 with
the page (plain) or 422 with the form's fragment (HTMX), answers kept,
nothing saved. Register is a 404 while `plants_add` is off (AC12).

Contracts G2 fixed: the form fields are `genus`, `full_name`, `held`
(`yes` / `no`), `source`, `source_note`, `notes`, plus the hidden `checked`
and the Admin's `keep_genus_word`; Correct posts only the fields it shows,
by the same names.
"""

import re

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.utils.html import escape

from cucumber.accounts.tests.helpers import Response, redirect_target, text
from cucumber.core.tests.rows import give_sku, issue_sku, make_plant
from cucumber.core.tests.trail import audit_mark, audit_rows_since
from cucumber.ids.formats import plant_id
from cucumber.plants.models import Plant
from cucumber.plants.tests.conftest import (
    OUTSIDE_THE_WINDOW,
    linked_plant,
    plant_count,
    plant_made_by,
)

pytestmark = pytest.mark.django_db

NEW = "/plants/new/"
HTMX = {"HX-Request": "true"}
FORM = {
    "genus": "PHL",
    "full_name": "gloriosum",
    "held": "yes",
    "source": "gift",
    "source_note": "",
    "notes": "",
}
LATE = OUTSIDE_THE_WINDOW.total_seconds() / 60


def client_of(who: User) -> Client:
    client = Client()
    client.force_login(who)
    return client


def page_of(plant: int, action: str = "") -> str:
    return f"/plants/{plant}/" + (f"{action}/" if action else "")


def checked_value(response: Response) -> str:
    found = re.search(r'<input[^>]*name="checked"[^>]*value="([^"]*)"', text(response))
    assert found, "no hidden `checked` on the page"
    return found.group(1)


def field_names(response: Response) -> set[str]:
    return set(
        re.findall(r'<(?:input|select|textarea)[^>]*name="([a-z_]+)"', text(response))
    )


@pytest.fixture
def tech_client(tech: User) -> Client:
    return client_of(tech)


# --------------------------------------------------------- Register: who (AC5)
def test_ac12_with_adding_off_register_is_a_404(
    tech_client: Client, adding_off: None
) -> None:
    assert tech_client.get(NEW).status_code == 404
    assert tech_client.post(NEW, FORM).status_code == 404
    assert not Plant.objects.filter(full_name="gloriosum").exists()


@pytest.mark.parametrize("person", ["read_only", "no_role"])
def test_ac5_read_only_and_no_role_get_the_no_access_page(
    person: str, adding_on: None, request: pytest.FixtureRequest
) -> None:
    client = client_of(request.getfixturevalue(person))

    assert client.get(NEW).status_code == 403
    assert client.post(NEW, FORM).status_code == 403


def test_ac5_the_form_asks_the_designs_fields_in_order(
    tech_client: Client, adding_on: None
) -> None:
    response = tech_client.get(NEW)
    html = text(response)

    assert response.status_code == 200
    assert "no-store" in response["Cache-Control"]
    places = [html.index(f'name="{name}"') for name in FORM]
    assert places == sorted(places)
    assert escape("Don't type the genus: it is shown in front.") in html


def test_ac5_held_now_has_no_default(tech_client: Client, adding_on: None) -> None:
    radios = re.findall(r'<input[^>]*name="held"[^>]*>', text(tech_client.get(NEW)))

    assert len(radios) == 2
    assert not any("checked" in radio for radio in radios)


def test_ac11_a_switched_off_genus_is_not_offered(
    tech_client: Client, adding_on: None, switched_off_genus: str
) -> None:
    html = text(tech_client.get(NEW))

    assert 'value="PHL"' in html
    assert f'value="{switched_off_genus}"' not in html


def test_ac4_the_name_and_genus_are_carried_over(
    tech_client: Client, adding_on: None
) -> None:
    html = text(tech_client.get(NEW, {"name": "kerrii", "genus": "HYA"}))

    assert re.search(r'<input[^>]*name="full_name"[^>]*value="kerrii"', html)
    assert re.search(r'<option[^>]*value="HYA"[^>]*selected', html)


# -------------------------------------------------------- Register: saved (AC9)
def test_ac9_a_plain_save_lands_on_the_plant_with_its_number(
    tech_client: Client, adding_on: None
) -> None:
    response = tech_client.post(NEW, FORM)

    plant = Plant.objects.get(full_name="gloriosum")
    assert response.status_code == 302
    assert redirect_target(response)[0] == page_of(plant.pk)
    landed = tech_client.get(page_of(plant.pk))
    assert f"{plant_id(plant.pk)} registered." in text(landed)


def test_ac9_an_htmx_save_is_a_204_with_hx_redirect(
    tech_client: Client, adding_on: None
) -> None:
    response = tech_client.post(NEW, FORM, headers=HTMX)

    plant = Plant.objects.get(full_name="gloriosum")
    assert response.status_code == 204
    assert response["HX-Redirect"] == page_of(plant.pk)


def test_q4_a_second_save_lands_on_the_plant(
    tech_client: Client, adding_on: None
) -> None:
    tech_client.post(NEW, FORM)

    again = tech_client.post(NEW, FORM, follow=True)

    plant = Plant.objects.get(full_name="gloriosum")
    assert again.redirect_chain[-1][0] == page_of(plant.pk)
    assert f"{plant_id(plant.pk)} was already registered." in text(again)


def test_ac5_a_wanted_plant_needs_no_source(
    tech_client: Client, adding_on: None
) -> None:
    tech_client.post(NEW, {**FORM, "held": "no", "source": ""})

    assert Plant.objects.get(full_name="gloriosum").status == "candidate"


# --------------------------------------------- Register: likely duplicates (AC6)
@pytest.fixture
def pink_princess(user: int) -> int:
    return make_plant(user, full_name="Pink Princess")


def test_ac6_likely_duplicates_are_shown_before_saving(
    tech_client: Client, adding_on: None, pink_princess: int
) -> None:
    before = plant_count()

    response = tech_client.post(NEW, {**FORM, "full_name": "pink princes"})

    html = text(response)
    assert response.status_code == 200
    assert "Check these first" in html
    assert f'href="{page_of(pink_princess)}"' in html
    assert "None of these: save" in html
    assert plant_count() == before


def test_ac6_the_htmx_panel_is_a_422_fragment(
    tech_client: Client, adding_on: None, pink_princess: int
) -> None:
    response = tech_client.post(
        NEW, {**FORM, "full_name": "pink princes"}, headers=HTMX
    )

    assert response.status_code == 422
    assert "Check these first" in text(response)
    assert "<html" not in text(response)


def test_ac6_none_of_these_saves(
    tech_client: Client, adding_on: None, pink_princess: int
) -> None:
    form = {**FORM, "full_name": "pink princes"}
    shown = tech_client.post(NEW, form)

    saved = tech_client.post(NEW, {**form, "checked": checked_value(shown)})

    assert saved.status_code == 302
    assert Plant.objects.filter(full_name="pink princes").exists()


def test_ac6_changing_the_name_shows_the_list_again(
    tech_client: Client, adding_on: None, pink_princess: int
) -> None:
    shown = tech_client.post(NEW, {**FORM, "full_name": "pink princes"})

    again = tech_client.post(
        NEW, {**FORM, "full_name": "pink princesss", "checked": checked_value(shown)}
    )

    assert again.status_code == 200
    assert "Check these first" in text(again)
    assert not Plant.objects.filter(full_name="pink princesss").exists()


def test_ac6_changing_the_genus_shows_the_list_again(
    tech_client: Client, adding_on: None, pink_princess: int
) -> None:
    shown = tech_client.post(NEW, {**FORM, "full_name": "pink princes"})

    again = tech_client.post(
        NEW,
        {
            **FORM,
            "genus": "HYA",
            "full_name": "pink princes",
            "checked": checked_value(shown),
        },
    )

    assert "Check these first" in text(again)


def test_ac6_no_duplicates_saves_at_once(tech_client: Client, adding_on: None) -> None:
    assert tech_client.post(NEW, {**FORM, "full_name": "kerrii"}).status_code == 302


# --------------------------------------------------- Register: refused (§9)
@pytest.mark.parametrize(
    ("change", "words"),
    [
        ({"full_name": ""}, 'Enter a plant name, without "?" marks.'),
        ({"held": ""}, "Say whether we have it now."),
        ({"source": ""}, "Choose where the plant came from."),
        ({"notes": "n" * 1001}, "Keep this to 1000 characters or fewer."),
    ],
)
def test_section9_a_refusal_shows_its_words_and_keeps_the_answers(
    tech_client: Client, adding_on: None, change: dict[str, str], words: str
) -> None:
    before = plant_count()

    plain = tech_client.post(NEW, {**FORM, **change})
    htmx = tech_client.post(NEW, {**FORM, **change}, headers=HTMX)

    assert plain.status_code == 200 and htmx.status_code == 422
    assert escape(words) in text(plain)
    assert 'value="gloriosum"' in text(plain) or change.get("full_name") == ""
    assert plant_count() == before


def test_ac8_the_genus_word_offers_the_fix_as_a_button(
    tech_client: Client, adding_on: None
) -> None:
    html = text(tech_client.post(NEW, {**FORM, "full_name": "Philodendron gloriosum"}))

    assert "The genus is shown in front of the name already." in html
    fix = re.search(
        r'<button[^>]*name="full_name"[^>]*value="gloriosum"[^>]*>(.*?)</button>',
        html,
        re.DOTALL,
    )
    assert fix and "Save as" in fix.group(1)
    assert "Keep as typed" not in html


def test_ac8_the_admin_also_sees_keep_as_typed(admin: User, adding_on: None) -> None:
    html = text(
        client_of(admin).post(NEW, {**FORM, "full_name": "Philodendron gloriosum"})
    )

    assert "Keep as typed" in html


def test_ac8_keep_as_typed_saves_for_the_admin(admin: User, adding_on: None) -> None:
    typed = "Philodendron gloriosum"

    response = client_of(admin).post(
        NEW, {**FORM, "full_name": typed, "keep_genus_word": "on"}
    )

    assert response.status_code == 302
    assert Plant.objects.filter(full_name=typed).exists()


def test_f5_a_forged_keep_from_a_tech_is_a_403(
    tech_client: Client, adding_on: None
) -> None:
    response = tech_client.post(
        NEW, {**FORM, "full_name": "Philodendron gloriosum", "keep_genus_word": "on"}
    )

    assert response.status_code == 403


def test_ac7_the_same_name_links_the_plant_that_has_it(
    tech_client: Client, adding_on: None, user: int
) -> None:
    """The exact name is a likely duplicate too; after "None of these" the
    service refuses it, and the page links the plant (F13)."""
    existing = make_plant(user, full_name="gloriosum")
    shown = tech_client.post(NEW, FORM)

    refused = tech_client.post(NEW, {**FORM, "checked": checked_value(shown)})

    html = text(refused)
    assert refused.status_code == 200
    assert "already has this name." in html
    assert f'href="{page_of(existing)}"' in html


# ------------------------------------------------------- the plant page (AC13)
def test_ac13_the_plant_page_shows_the_facts(tech_client: Client, admin: User) -> None:
    plant = plant_made_by(
        admin, 0, full_name="gloriosum", source_note="Green Leaf", notes="shade"
    )
    issue_sku(plant, "PHL005", admin.pk)  # issued, then replaced: a former SKU
    give_sku(plant, "PHL006", admin.pk)

    response = tech_client.get(page_of(plant))
    html = text(response)

    assert response.status_code == 200
    assert "no-store" in response["Cache-Control"]
    for fact in [
        "Philodendron gloriosum",
        plant_id(plant),
        "PHL006",
        "PHL005",
        "Collection",
        "Gift",
        "Green Leaf",
        "shade",
        "admin",  # registered by: first name
    ]:
        assert fact in html, fact


def test_ac13_the_zoho_reference_shows_to_the_admin_only(
    admin: User, tech: User
) -> None:
    plant = linked_plant(admin)

    assert "ZR-77" in text(client_of(admin).get(page_of(plant)))
    assert "ZR-77" not in text(client_of(tech).get(page_of(plant)))


@pytest.mark.parametrize("status", ["voided", "retired"])
def test_ac13_a_voided_or_retired_plant_still_opens(
    tech_client: Client, user: int, status: str
) -> None:
    assert tech_client.get(page_of(make_plant(user, status=status))).status_code == 200


def test_an_unknown_plant_is_a_404(tech_client: Client) -> None:
    assert tech_client.get(page_of(999_999)).status_code == 404


def test_ac14_correct_is_offered_when_a_field_is_open(
    tech: User, read_only: User, admin: User, user: int
) -> None:
    plant = make_plant(user)
    voided = make_plant(user, full_name="Gone", status="voided")
    edit = f'href="{page_of(plant, "edit")}"'

    assert edit in text(client_of(tech).get(page_of(plant)))
    assert edit not in text(client_of(read_only).get(page_of(plant)))
    assert page_of(voided, "edit") not in text(client_of(admin).get(page_of(voided)))


# ------------------------------------------------------------- Correct (AC14)
def test_ac14_correct_shows_only_the_open_fields(
    tech: User, admin: User, user: int
) -> None:
    plant = plant_made_by(admin, LATE)

    tech_fields = field_names(client_of(tech).get(page_of(plant, "edit")))
    admin_fields = field_names(client_of(admin).get(page_of(plant, "edit")))

    assert {"source", "source_note", "notes"} <= tech_fields
    assert "full_name" not in tech_fields
    assert {"full_name", "source", "source_note", "notes"} <= admin_fields
    assert not {"genus", "status", "sku", "zoho_ref", "vendor"} & admin_fields


def test_ac14_a_saved_correction_lands_on_the_plant(tech: User, admin: User) -> None:
    plant = plant_made_by(admin, LATE)

    client = client_of(tech)  # the message waits in this client's session

    response = client.post(
        page_of(plant, "edit"), {"source": "gift", "source_note": "", "notes": "moved"}
    )

    assert response.status_code == 302
    assert redirect_target(response)[0] == page_of(plant)
    assert Plant.objects.get(pk=plant).notes == "moved"
    assert "Saved." in text(client.get(page_of(plant)))


def test_ac14_a_forged_name_change_is_a_403(tech: User, admin: User) -> None:
    plant = plant_made_by(admin, LATE, full_name="gloriosum")
    mark = audit_mark()

    response = client_of(tech).post(page_of(plant, "edit"), {"full_name": "renamed"})

    assert response.status_code == 403
    assert audit_rows_since(mark, "plants") == []


def test_ac14_too_late_is_a_message_and_the_form_again(tech: User) -> None:
    plant = plant_made_by(tech, LATE, full_name="glorisum")

    response = client_of(tech).post(page_of(plant, "edit"), {"full_name": "gloriosum"})

    assert response.status_code == 200
    assert "The 10 minutes to change this have passed. Ask the Admin." in text(response)
    assert "full_name" not in field_names(response)
    assert Plant.objects.get(pk=plant).full_name == "glorisum"


def test_ac14_read_only_changes_nothing(read_only: User, admin: User) -> None:
    plant = plant_made_by(admin, LATE)
    mark = audit_mark()

    response = client_of(read_only).post(page_of(plant, "edit"), {"notes": "mine"})

    assert response.status_code == 403
    assert audit_rows_since(mark, "plants") == []
