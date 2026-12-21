"""U1.1 AC1–AC4, AC15, design §3, §10, §11, Q1 and Q3: the Plants page.

`/plants/` lists Collection and Portfolio plants (I-3), 50 a page (Q3 a),
narrows by `?status=` (I-2) and searches with `?q=`; a plant ID redirects
to its page. The search box is in the top bar on a desktop and an icon to
the Plants page on a phone (Q1 a). Plus the Admin page the menu fold needs
(Q2 a, review F7).

Contracts G2 fixed: the box is a GET form to `/plants/` with one field `q`
inside the top bar's `kit-search` place; the phone icon is a link to
`/plants/` with the class `kit-search-icon`; the Plants page's own box has
`autofocus`; paging is `?page=` with "Page 1 of 2", *Previous*, *Next*.
"""

import re

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.utils.html import escape

from cucumber.accounts.tests.helpers import HOME, Response, text
from cucumber.core.tests.rows import give_sku, issue_sku, make_plant
from cucumber.ids.formats import plant_id
from cucumber.plants.tests.conftest import plant_in

pytestmark = pytest.mark.django_db

PLANTS = "/plants/"
ADMIN_HOME = "/admin/"
PAGE_SIZE = 50
NO_STORE = "no-store"


def client_of(who: User) -> Client:
    client = Client()
    client.force_login(who)
    return client


@pytest.fixture
def tech_client(tech: User) -> Client:
    return client_of(tech)


def plant_links(response: Response) -> list[str]:
    return re.findall(r'href="/plants/(\d+)/"', text(response))


def search_form(html: str) -> str:
    """The top bar (`<header class="kit-top-bar">`), where the search goes."""
    found = re.search(r'<header class="kit-top-bar.*?</header>', html, re.DOTALL)
    assert found, "no top bar"
    return found.group(0)


# --------------------------------------------------------- who sees it (AC13)
@pytest.mark.parametrize("person", ["admin", "supervisor", "tech", "read_only"])
def test_every_role_opens_the_plants_page(
    person: str, request: pytest.FixtureRequest
) -> None:
    response = client_of(request.getfixturevalue(person)).get(PLANTS)

    assert response.status_code == 200
    assert NO_STORE in response["Cache-Control"]


def test_no_role_is_refused(no_role: User) -> None:
    assert client_of(no_role).get(PLANTS).status_code == 403


def test_the_page_answers_only_get(tech_client: Client) -> None:
    assert tech_client.post(PLANTS).status_code == 405


# ------------------------------------------------------------ the list (AC3)
def listed_plants(user: int) -> dict[str, int]:
    """One plant of every status, named by it."""
    made = {
        status: make_plant(user, full_name=f"velvet {status}", status=status)
        for status in ("candidate", "collection", "retired", "voided")
    }
    portfolio = plant_in("portfolio", user, full_name="velvet portfolio")
    return {**made, "portfolio": portfolio}


def links_to(made: dict[str, int], *statuses: str) -> set[str]:
    return {str(made[status]) for status in statuses}


def test_i3_the_list_is_collection_and_portfolio_by_genus_then_name(
    tech_client: Client, user: int
) -> None:
    b = make_plant(user, full_name="b gloriosum", status="collection")
    a = make_plant(user, full_name="a melanochrysum", status="collection")
    alc = make_plant(user, genus_code="ALC", full_name="Z", status="collection")
    for status in ("candidate", "retired", "voided"):
        make_plant(user, full_name=status, status=status)

    assert plant_links(tech_client.get(PLANTS)) == [str(alc), str(a), str(b)]


def test_i3_a_search_still_finds_candidate_and_retired(
    tech_client: Client, user: int
) -> None:
    made = listed_plants(user)

    found = set(plant_links(tech_client.get(PLANTS, {"q": "velvet"})))

    assert found == links_to(made, "candidate", "collection", "portfolio", "retired")


@pytest.mark.parametrize("status", ["collection", "portfolio"])
@pytest.mark.parametrize("typed", ["", "velvet", "Philodendron"])
def test_i2_a_picked_status_lists_only_that_status(
    status: str, typed: str, tech_client: Client, user: int
) -> None:
    made = listed_plants(user)

    response = tech_client.get(PLANTS, {"q": typed, "status": status})

    assert set(plant_links(response)) == links_to(made, status)


def test_i2_an_id_word_outside_the_picked_status_is_not_listed(
    tech_client: Client, user: int
) -> None:
    made = listed_plants(user)
    typed = f"{plant_id(made['retired'])} velvet"

    response = tech_client.get(PLANTS, {"q": typed, "status": "collection"})

    assert set(plant_links(response)) == links_to(made, "collection")


@pytest.mark.parametrize("status", ["retired", "voided", "nonsense"])
def test_i2_any_other_status_is_no_filter(
    status: str, tech_client: Client, user: int
) -> None:
    made = listed_plants(user)

    response = tech_client.get(PLANTS, {"status": status})

    assert set(plant_links(response)) == links_to(made, "collection", "portfolio")


def test_i2_the_filter_links_keep_the_search_and_toggle_off(
    tech_client: Client,
) -> None:
    html = text(tech_client.get(PLANTS, {"q": "velvet", "status": "collection"}))

    assert 'href="?q=velvet"' in html  # the picked one: tap again to clear
    assert 'href="?q=velvet&amp;status=portfolio"' in html
    assert '<input type="hidden" name="status" value="collection">' in html


def test_i2_paging_keeps_the_filter(tech_client: Client, user: int) -> None:
    for number in range(PAGE_SIZE + 1):
        make_plant(user, full_name=f"Velvet {number:02}", status="collection")

    html = text(tech_client.get(PLANTS, {"status": "collection"}))

    assert 'href="?status=collection&amp;page=2"' in html


@pytest.mark.parametrize(
    ("query", "message"),
    [
        ({}, "No Collection or Portfolio plants yet."),
        ({"status": "portfolio"}, "No Portfolio plants yet."),
        ({"q": "kerrii", "status": "portfolio"}, "No Portfolio plant matches kerrii."),
    ],
)
def test_i3_the_empty_list_says_what_was_looked_at(
    query: dict[str, str], message: str, tech_client: Client, user: int
) -> None:
    make_plant(user, full_name="kerrii", status="candidate")

    assert message in text(tech_client.get(PLANTS, query))


def test_ac1_a_row_shows_the_sku_else_the_plt_number(
    tech_client: Client, user: int
) -> None:
    with_sku = make_plant(user, full_name="gloriosum")
    give_sku(with_sku, "PHL005", user)
    without = make_plant(user, full_name="melanochrysum")

    html = text(tech_client.get(PLANTS))

    assert "PHL005" in html
    assert plant_id(without) in html
    assert plant_id(with_sku) not in html


def test_q3_the_list_is_fifty_a_page(tech_client: Client, user: int) -> None:
    for number in range(PAGE_SIZE + 1):
        make_plant(user, full_name=f"Velvet {number:02}")

    first = tech_client.get(PLANTS)
    second = tech_client.get(PLANTS, {"page": 2})

    assert len(plant_links(first)) == PAGE_SIZE
    assert "Page 1 of 2" in text(first)
    assert 'href="?page=2"' in text(first) or "page=2" in text(first)
    assert len(plant_links(second)) == 1
    assert "Page 2 of 2" in text(second)
    assert "Previous" in text(second)


@pytest.mark.parametrize("typed", ["", "Philodendron"], ids=["blank", "genus-only"])
def test_q3_a_page_reads_only_its_own_fifty_rows(
    typed: str, tech_client: Client, user: int
) -> None:
    for number in range(PAGE_SIZE + 1):
        make_plant(user, full_name=f"Velvet {number:02}")

    with CaptureQueriesContext(connection) as queries:
        response = tech_client.get(PLANTS, {"q": typed})

    assert len(plant_links(response)) == PAGE_SIZE
    reads = [
        sql["sql"]
        for sql in queries.captured_queries
        if sql["sql"].startswith("SELECT") and 'FROM "plants"' in sql["sql"]
    ]
    # U5.2: the Available column reads the shown plants' own rows by id.
    bounded = ("COUNT(", "LIMIT", '"plants"."id" IN (')
    assert reads and all(any(b in sql for b in bounded) for sql in reads), reads


def test_q3_paging_keeps_the_search(tech_client: Client, user: int) -> None:
    for number in range(PAGE_SIZE + 1):
        make_plant(user, full_name=f"Velvet {number:02}")

    html = text(tech_client.get(PLANTS, {"q": "velvet"}))

    next_links = re.findall(r'href="([^"]*page=2[^"]*)"', html)
    assert next_links and all("q=velvet" in link for link in next_links)


# ---------------------------------------------------------- search (AC1, AC2)
def test_ac2_a_plt_number_redirects_to_the_plant(
    tech_client: Client, user: int
) -> None:
    plant = make_plant(user, full_name="gloriosum")

    response = tech_client.get(PLANTS, {"q": plant_id(plant)})

    assert response.status_code == 302
    assert response["Location"] == f"{PLANTS}{plant}/"


def test_ac2_a_former_sku_says_what_it_is_now(tech_client: Client, user: int) -> None:
    plant = make_plant(user, full_name="gloriosum")
    issue_sku(plant, "PHL005", user)  # issued, then replaced: a former SKU
    give_sku(plant, "PHL006", user)

    response = tech_client.get(PLANTS, {"q": "PHL005"}, follow=True)

    assert response.redirect_chain[-1][0] == f"{PLANTS}{plant}/"
    assert "PHL005 is now PHL006" in text(response)


def test_ac1b_rows_show_close_match_and_the_reason(
    tech_client: Client, user: int
) -> None:
    make_plant(user, full_name="Stingray")
    plant = make_plant(user, full_name="gloriosum")

    close = text(tech_client.get(PLANTS, {"q": "stingrey"}))
    reason = text(tech_client.get(PLANTS, {"q": f"{plant_id(plant)} stingray"}))

    assert "Close match" in close
    assert escape(f"Matched {plant_id(plant)}") in reason


def test_f3_a_very_long_search_is_answered(tech_client: Client) -> None:
    assert tech_client.get(PLANTS, {"q": "pink " * 1000}).status_code == 200


def test_the_search_text_is_shown_escaped(tech_client: Client) -> None:
    html = text(tech_client.get(PLANTS, {"q": "<script>x</script>"}))

    assert "<script>x</script>" not in html


# ------------------------------------------------------- nothing found (AC4)
def test_ac4_nothing_found_offers_register_with_the_name(tech_client: Client) -> None:
    html = text(tech_client.get(PLANTS, {"q": "kerrii"}))

    assert "No plant matches" in html and "kerrii" in html
    assert 'href="/plants/new/?name=kerrii"' in html


def test_ac4_a_genus_in_front_is_carried_as_the_genus(tech_client: Client) -> None:
    html = text(tech_client.get(PLANTS, {"q": "hoya kerrii"}))

    link = re.search(r'href="(/plants/new/\?[^"]*)"', html)
    assert link is not None
    assert "name=kerrii" in link.group(1) and "genus=HYA" in link.group(1)


def test_ac4_read_only_is_not_offered_register(read_only: User) -> None:
    html = text(client_of(read_only).get(PLANTS, {"q": "kerrii"}))

    assert "No plant matches" in html
    assert "/plants/new/" not in html


# -------------------------------------------------- the search box (Q1 a, AC1)
@pytest.mark.parametrize("person", ["admin", "tech", "read_only"])
def test_q1_every_page_has_the_search_box_and_the_phone_icon(
    person: str, request: pytest.FixtureRequest
) -> None:
    html = search_form(text(client_of(request.getfixturevalue(person)).get(HOME)))

    assert re.search(r'<form[^>]*action="/plants/"', html)
    assert 'method="get"' in html.lower()
    assert 'name="q"' in html
    icons = [tag for tag in re.findall(r"<a\b[^>]*>", html) if "kit-search-icon" in tag]
    assert icons and all('href="/plants/"' in tag for tag in icons)


def test_q1_an_account_with_no_role_gets_no_search(no_role: User) -> None:
    html = search_form(text(client_of(no_role).get(HOME)))

    assert "/plants/" not in html


def test_q1_the_plants_page_box_is_ready_to_type(tech_client: Client) -> None:
    boxes = page_boxes(text(tech_client.get(PLANTS)))

    assert any("autofocus" in box for box in boxes)


def test_q1_the_box_keeps_what_was_typed(tech_client: Client) -> None:
    boxes = page_boxes(text(tech_client.get(PLANTS, {"q": "kerrii"})))

    assert any('value="kerrii"' in box for box in boxes)


def page_boxes(html: str) -> list[str]:
    """The `q` inputs in the page itself, below the top bar."""
    body = html.split("</header>", 1)[-1]
    return [tag for tag in re.findall(r"<input\b[^>]*>", body) if 'name="q"' in tag]


# ------------------------------------------------- the Admin page (Q2 a, F7)
def test_q2_the_admin_page_links_staff_and_lists(admin: User) -> None:
    response = client_of(admin).get(ADMIN_HOME)

    assert response.status_code == 200
    assert 'href="/staff/"' in text(response)
    assert 'href="/lists/"' in text(response)
    assert NO_STORE in response["Cache-Control"]


@pytest.mark.parametrize("person", ["supervisor", "tech", "read_only"])
def test_q2_only_the_admin_opens_the_admin_page(
    person: str, request: pytest.FixtureRequest
) -> None:
    assert client_of(request.getfixturevalue(person)).get(ADMIN_HOME).status_code == 403


# ------------------------------------------------- search as you type (I-4)
TYPING = {"HX-Request": "true"}


def test_i4_the_box_searches_as_you_type_and_keeps_the_url(
    tech_client: Client,
) -> None:
    html = text(tech_client.get(PLANTS))

    box = re.search(r'<input type="search"[^>]*autofocus[^>]*>', html)
    assert box and 'hx-get="/plants/"' in box[0] and 'hx-push-url="true"' in box[0]
    assert 'id="plant-results"' in html


def test_i4_a_typed_id_is_listed_not_opened(tech_client: Client, user: int) -> None:
    plant = make_plant(user, full_name="gloriosum")

    response = tech_client.get(PLANTS, {"q": plant_id(plant)}, headers=TYPING)

    assert response.status_code == 200
    assert plant_links(response) == [str(plant)]


def test_i4_a_seller_search_says_so_when_nothing_matches(
    tech_client: Client, user: int
) -> None:
    make_plant(user, source="purchase", source_note="Green Leaf")

    html = text(tech_client.get(PLANTS, {"q": "blue leaf"}))

    assert "No plant matches blue leaf." in html
