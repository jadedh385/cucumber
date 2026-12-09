"""U0.10b AC27–AC32, design §3–§5, §9, §12: the Lists, item and Add pages.

Every change goes through U0.9's writers; a save answers 204 + `HX-Redirect`
to HTMX and 302 to a plain POST, "Saved." in the session; a refusal answers
422 with the form's fragment (HTMX) or 200 with the whole page, the message
by its field, and nothing saved.

Contracts the G3 build follows: the fields are `code`, `label`,
`reason_code` and `note`; the addresses and names of design §4.
"""

import logging
import re

import pytest
from django.contrib.auth.models import User
from django.test import Client

from cucumber.accounts.permissions import Role
from cucumber.accounts.tests.helpers import Response, text
from cucumber.core.refusals import MESSAGES
from cucumber.core.tests.stock import make_staff
from cucumber.core.tests.trail import NO_LONGER_USED
from cucumber.references.forms import AddItemForm, LabelForm
from cucumber.references.lists import LIST_RULES, ListName
from cucumber.references.reading import item
from cucumber.references.tests.support import (
    ADDABLE,
    FIXED,
    SEEDED,
    SWITCHABLE,
    nothing_written,
    switched_off,
)

pytestmark = pytest.mark.django_db

LISTS = "/lists/"
HTMX = {"HX-Request": "true"}
SAVED = "Saved."
SECTIONS = [
    "stages", "media_codes", "locations", "genera", "container_types",
    "sale_channels", "media_components", "media_units",
]  # fmt: skip
FIXED_SECTIONS = ["actions", "count_units"]
NOT_ADDABLE = ["stages", "locations", "actions", "count_units", "nonsense"]
A_REASON = {"reason_code": NO_LONGER_USED}
M = ListName.MEDIA_CODES


def page_of(name: ListName | str, code: str, action: str = "") -> str:
    return f"{LISTS}{name}/{code}/" + (f"{action}/" if action else "")


@pytest.fixture
def owner(admin: User) -> Client:
    client = Client()
    client.force_login(admin)
    return client


# ------------------------------------------------------- the Lists page (AC27)
def test_the_admin_sees_every_list_in_the_designs_order(owner: Client) -> None:
    html = text(owner.get(LISTS))

    places = [html.index(f'id="{section}"') for section in SECTIONS + FIXED_SECTIONS]
    assert places == sorted(places)
    for name, code in SEEDED.items():
        assert f'href="{page_of(name, code)}"' in html
    for code in FIXED.values():
        assert code in html


def test_jump_links_lead_to_each_section(owner: Client) -> None:
    html = text(owner.get(LISTS))

    assert [s for s in SECTIONS if f'href="#{s}"' not in html] == []


def test_only_the_three_lists_that_take_a_new_code_have_add(owner: Client) -> None:
    html = text(owner.get(LISTS))

    assert {
        s for s in SECTIONS + FIXED_SECTIONS if f'href="{LISTS}{s}/new-item/"' in html
    } == {name.value for name in ADDABLE}


def test_a_fixed_lists_rows_have_no_link(owner: Client) -> None:
    html = text(owner.get(LISTS))

    assert [f for f in FIXED_SECTIONS if f'href="{LISTS}{f}/' in html] == []
    assert html.count("fixed") >= len(FIXED_SECTIONS)


def test_a_switched_off_item_is_kept_and_shown_off(owner: Client) -> None:
    switched_off(M, "M002")

    html = text(owner.get(LISTS))

    assert f'href="{page_of(M, "M002")}"' in html
    assert "Off" in html


@pytest.mark.parametrize("role", [Role.SUPERVISOR, Role.TECH, Role.READ_ONLY, None])
def test_other_roles_get_the_403_page_and_no_link(role: Role | None) -> None:
    client = Client()
    client.force_login(make_staff(f"p_{role or 'none'}", role))

    assert client.get(LISTS).status_code == 403
    assert f'href="{LISTS}"' not in text(client.get("/"))


def test_the_admin_has_a_lists_link_on_the_admin_page(owner: Client) -> None:
    """Lists is under the Admin menu item since U1.1 (Q2 a)."""
    assert f'href="{LISTS}"' in text(owner.get("/admin/"))


# ------------------------------------------------- item and Add pages (§4)
@pytest.mark.parametrize(
    "address",
    [
        f"{LISTS}nonsense/M001/",
        f"{LISTS}media_codes/M999/",
        f"{LISTS}actions/intake/",
        f"{LISTS}media_codes/M%00/",
        *[f"{LISTS}{name}/new-item/" for name in NOT_ADDABLE],
    ],
)
def test_an_unknown_list_code_or_fixed_list_is_404(owner: Client, address: str) -> None:
    assert owner.get(address).status_code == 404


@pytest.mark.parametrize("name", SEEDED, ids=str)
def test_an_item_page_shows_its_label_code_and_state(
    owner: Client, name: ListName
) -> None:
    code = SEEDED[name]
    response = owner.get(page_of(name, code))
    html = text(response)

    assert response.status_code == 200
    assert item(name, code).label in html  # type: ignore[union-attr]
    assert code in html
    assert "On" in html
    assert f'action="{page_of(name, code, "label")}"' in html
    assert "no-store" in response["Cache-Control"]


@pytest.mark.parametrize("name", SWITCHABLE, ids=str)
def test_an_on_item_offers_switch_off_and_an_off_item_switch_on(
    owner: Client, name: ListName
) -> None:
    code = SEEDED[name]
    on = text(owner.get(page_of(name, code)))
    switched_off(name, code)
    off = text(owner.get(page_of(name, code)))

    assert page_of(name, code, "off") in on and page_of(name, code, "on") not in on
    assert page_of(name, code, "on") in off and page_of(name, code, "off") not in off


def test_a_location_has_no_switch(owner: Client) -> None:
    html = text(owner.get(page_of(ListName.LOCATIONS, "lab")))

    assert page_of(ListName.LOCATIONS, "lab", "off") not in html
    assert page_of(ListName.LOCATIONS, "lab", "on") not in html


@pytest.mark.parametrize("name", ADDABLE, ids=str)
def test_an_add_page_is_no_store(owner: Client, name: ListName) -> None:
    response = owner.get(f"{LISTS}{name}/new-item/")

    assert response.status_code == 200
    assert "no-store" in response["Cache-Control"]
    assert 'name="label"' in text(response)
    # U3.4a G4: a list that makes its keys asks for the label alone.
    assert ('name="code"' in text(response)) is not LIST_RULES[name].key_made


def test_a_container_type_coded_new_has_its_own_page(owner: Client) -> None:
    owner.post(f"{LISTS}container_types/new-item/", {"code": "new", "label": "Odd"})

    response = owner.get(page_of(ListName.CONTAINER_TYPES, "new"))

    assert response.status_code == 200
    assert "Odd" in text(response)


@pytest.mark.parametrize("action", ["label", "off", "on"])
def test_a_get_on_a_button_address_is_405(owner: Client, action: str) -> None:
    assert owner.get(page_of(M, "M001", action)).status_code == 405


# ------------------------------------------------------------- saves
@pytest.mark.parametrize("headers", [{}, HTMX], ids=["plain", "htmx"])
def test_an_add_saves_and_goes_to_the_new_items_page(
    owner: Client, headers: dict[str, str]
) -> None:
    response = owner.post(
        f"{LISTS}media_codes/new-item/",
        {"code": "M777", "label": "BA 2"},
        headers=headers,
    )

    assert answered_saved(response, page_of(M, "M777"), headers)
    assert item(M, "M777").label == "BA 2"  # type: ignore[union-attr]
    assert SAVED in text(owner.get(page_of(M, "M777")))


@pytest.mark.parametrize("headers", [{}, HTMX], ids=["plain", "htmx"])
def test_a_relabel_saves(owner: Client, headers: dict[str, str]) -> None:
    response = owner.post(
        page_of(M, "M001", "label"), {"label": "MS basal"}, headers=headers
    )

    assert answered_saved(response, page_of(M, "M001"), headers)
    assert item(M, "M001").label == "MS basal"  # type: ignore[union-attr]


@pytest.mark.parametrize("headers", [{}, HTMX], ids=["plain", "htmx"])
def test_a_switch_off_with_a_reason_then_on_saves(
    owner: Client, headers: dict[str, str]
) -> None:
    off = owner.post(
        page_of(M, "M001", "off"), {**A_REASON, "note": ""}, headers=headers
    )
    assert answered_saved(off, page_of(M, "M001"), headers)
    assert item(M, "M001").active is False  # type: ignore[union-attr]

    on = owner.post(page_of(M, "M001", "on"), headers=headers)
    assert answered_saved(on, page_of(M, "M001"), headers)
    assert item(M, "M001").active is True  # type: ignore[union-attr]


def test_a_relabel_to_the_same_label_still_says_saved(owner: Client) -> None:
    label = item(M, "M001").label  # type: ignore[union-attr]

    owner.post(page_of(M, "M001", "label"), {"label": label})

    assert SAVED in text(owner.get(page_of(M, "M001")))


def answered_saved(response: Response, target: str, headers: dict[str, str]) -> bool:
    if headers:
        return response.status_code == 204 and response["HX-Redirect"] == target
    return response.status_code == 302 and response["Location"] == target


# ---------------------------------------------------------- refusals (§5)
REFUSED_FORMS = [
    (
        "add bad code",
        f"{LISTS}media_codes/new-item/",
        {"code": "m1", "label": "X"},
        "media_codes_code_format",
    ),
    (
        "add taken",
        f"{LISTS}media_codes/new-item/",
        {"code": "M001", "label": "X"},
        "media_codes_pkey",
    ),
    (
        "add blank label",
        f"{LISTS}media_codes/new-item/",
        {"code": "M777", "label": " "},
        "media_codes_label_valid",
    ),
    (
        "label hidden char",
        page_of(M, "M001", "label"),
        {"label": "A\u200bB"},
        "media_codes_label_chars",
    ),
    (
        "label taken",
        page_of(M, "M001", "label"),
        {"label": "m002"},
        "media_codes_label_unique",
    ),
    (
        "off no reason",
        page_of(M, "M001", "off"),
        {"reason_code": "", "note": ""},
        "reason_required",
    ),
    (
        "off long note",
        page_of(M, "M001", "off"),
        {**A_REASON, "note": "x" * 501},
        "reason_note_too_long",
    ),
]


@pytest.mark.parametrize(
    ("address", "data", "rule"),
    [case[1:] for case in REFUSED_FORMS],
    ids=[case[0] for case in REFUSED_FORMS],
)
@pytest.mark.parametrize(
    ("headers", "status"), [({}, 200), (HTMX, 422)], ids=["plain", "htmx"]
)
def test_a_refusal_shows_by_its_field_and_saves_nothing(
    owner: Client,
    address: str,
    data: dict[str, str],
    rule: str,
    headers: dict[str, str],
    status: int,
    caplog: pytest.LogCaptureFixture,
) -> None:
    owner.post(page_of(M, "M002", "label"), {"label": "M002"})  # "m002" clashes with it

    with nothing_written(M), caplog.at_level(logging.WARNING, logger="cucumber"):
        response = owner.post(address, data, headers=headers)

    assert response.status_code == status
    assert str(MESSAGES[rule]).replace("'", "&#x27;") in text(response)
    assert caplog.records == []  # a writer's refusal writes no warning line


@pytest.mark.parametrize(
    ("action", "data"),
    [("label", {"label": " "}), ("off", {"reason_code": ""})],
)
def test_a_refused_plain_save_keeps_lists_current_in_the_menu(
    owner: Client, action: str, data: dict[str, str]
) -> None:
    """G4: the item page drawn at a button's address is still a Lists page."""
    html = text(owner.post(page_of(M, "M001", action), data))

    links = re.findall(r'<a\b[^>]*href="/admin/"[^>]*>', html)  # Lists is under Admin
    assert links
    assert all('aria-current="page"' in link for link in links)


def test_every_label_rule_shows_under_the_label_and_is_a_real_rule() -> None:
    """G4: the forms map the writers' label rules, and only rules that exist."""
    label_rules = {
        rule
        for rule in MESSAGES
        if "_label_" in rule or rule.startswith("genera_name_")
    }

    for form in (AddItemForm, LabelForm):
        on_label = {
            rule for rule, field in form.REFUSAL_FIELDS.items() if field == "label"
        }
        assert on_label == label_rules


def test_an_add_posted_empty_says_why(owner: Client) -> None:
    """G4: an empty POST is a refused form, not a silent unbound one."""
    response = owner.post(f"{LISTS}media_codes/new-item/", headers=HTMX)

    assert response.status_code == 422
    assert str(MESSAGES["media_codes_code_format"]) in text(response)


def test_a_refused_label_keeps_what_was_typed(owner: Client) -> None:
    html = text(
        owner.post(page_of(M, "M001", "label"), {"label": "A\u200bB"}, headers=HTMX)
    )

    assert 'value="A\u200bB"' in html


@pytest.mark.parametrize("headers", [{}, HTMX], ids=["plain", "htmx"])
def test_a_refusal_with_no_field_goes_back_with_a_message(
    owner: Client, headers: dict[str, str]
) -> None:
    """A reserved stage has no place in the order (§4, F13)."""
    stage = ListName.STAGES
    if item(stage, "P3").active:  # type: ignore[union-attr]
        switched_off(stage, "P3")

    response = owner.post(page_of(stage, "P3", "on"), headers=headers)

    assert answered_saved(response, page_of(stage, "P3"), headers)
    assert item(stage, "P3").active is False  # type: ignore[union-attr]
    html = text(owner.get(page_of(stage, "P3")))
    assert (
        str(MESSAGES["stages_active_needs_sort_order"]).replace("'", "&#x27;") in html
    )
    assert SAVED not in html
