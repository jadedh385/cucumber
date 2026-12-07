"""U5.2 spec Q8 a, design §5: availability on the Plants list and the plant page.

Contracts settled at G2 (design §15): the list's column is **Available**,
`Yes · 12 plants` or `No`; the plant page has a `<section id="availability">`
between the facts and the Batches table, headed "Availability".
"""

import re
from collections.abc import Callable

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext

from cucumber.accounts.tests.helpers import Response, text
from cucumber.batches.availability import SellableDetail
from cucumber.batches.tests.available_stock import (
    plants_at,
    portfolio,
    spec_fixture,
)
from cucumber.plants.tests.conftest import plant_in

pytestmark = pytest.mark.django_db

PLANTS = "/plants/"
FOUR_ROLES = ["admin", "supervisor", "tech", "read_only"]
P4 = "P4 · Growth maturity (potted plants)"  # as the Batches table shows it


def client_of(who: User) -> Client:
    client = Client()
    client.force_login(who)
    return client


def words(html: str) -> str:
    """The text a person reads: tags gone, spaces squeezed."""
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def row_of(response: Response, plant: int) -> str:
    """The list row that links to the plant, as read."""
    found = re.search(
        rf'<tr\b(?:(?!</tr>).)*href="/plants/{plant}/"(?:(?!</tr>).)*</tr>',
        text(response),
        re.DOTALL,
    )
    assert found, f"no row for plant {plant}"
    return words(found.group(0))


def section_of(response: Response) -> str:
    """The plant page's Availability section, as HTML."""
    found = re.search(
        r'<section id="availability".*?</section>', text(response), re.DOTALL
    )
    assert found, "no Availability section"
    return found.group(0)


def plant_page(who: User, plant: int) -> Response:
    return client_of(who).get(f"{PLANTS}{plant}/")


# -------------------------------------------------------------- the list
@pytest.mark.parametrize("person", FOUR_ROLES)
def test_every_role_sees_the_available_column(
    person: str, user: int, request: pytest.FixtureRequest
) -> None:
    portfolio(user)
    who: User = request.getfixturevalue(person)

    response = client_of(who).get(PLANTS)

    assert response.status_code == 200
    assert re.search(r"<th[^>]*>\s*Available\s*</th>", text(response))


def test_an_available_plant_reads_yes_and_its_number(tech: User, user: int) -> None:
    plant = portfolio(user, minimum=10)
    spec_fixture(tech, plant)

    row = row_of(client_of(tech).get(PLANTS), plant)

    assert row.endswith("Yes · 12 plants")


def test_one_plant_reads_in_the_singular(tech: User, user: int) -> None:
    plant = portfolio(user)
    plants_at(tech, plant, 1)

    assert row_of(client_of(tech).get(PLANTS), plant).endswith("Yes · 1 plant")


def not_in_the_portfolio(tech: User, user: int) -> int:
    plant = plant_in("collection", user)
    plants_at(tech, plant, 10)
    return plant


def with_no_stock(tech: User, user: int) -> int:
    plant = portfolio(user)
    plants_at(tech, plant, 10, stage="P2")
    return plant


def below_its_minimum(tech: User, user: int) -> int:
    plant = portfolio(user, minimum=10)
    plants_at(tech, plant, 6)
    return plant


@pytest.mark.parametrize(
    "make",
    [not_in_the_portfolio, with_no_stock, below_its_minimum],
    ids=lambda make: make.__name__,
)
def test_a_plant_that_is_not_available_reads_no(
    tech: User, user: int, make: Callable[[User, int], int]
) -> None:
    """Design Q2 a: no reason on the list; the plant page gives it."""
    plant = make(tech, user)

    row = row_of(client_of(tech).get(PLANTS), plant)

    assert row.endswith(" No")


def test_a_search_result_shows_the_column_too(tech: User, user: int) -> None:
    plant = portfolio(user, full_name="Searched")
    plants_at(tech, plant, 3)
    portfolio(user, sku="PHL005", full_name="Other")

    response = client_of(tech).get(PLANTS, {"q": "Searched"})

    assert row_of(response, plant).endswith("Yes · 3 plants")


def test_the_list_s_queries_do_not_grow_with_its_plants(tech: User, user: int) -> None:
    """F11: one `sellable` call for the page's plants, not one a row."""
    client = client_of(tech)
    for n in range(3):
        plant = portfolio(user, sku=f"PHL1{n:02d}", full_name=f"A{n}")
        plants_at(tech, plant, 2)
    client.get(PLANTS)  # warm the session
    with CaptureQueriesContext(connection) as few:
        client.get(PLANTS)
    for n in range(3, 30):
        plants_at(tech, portfolio(user, sku=f"PHL1{n:02d}", full_name=f"A{n}"), 2)

    with CaptureQueriesContext(connection) as many:
        response = client.get(PLANTS)

    assert row_of(response, plant).endswith("Yes · 2 plants")
    assert len(many) == len(few)


# ------------------------------------------------------------ the plant page
@pytest.mark.parametrize("person", FOUR_ROLES)
def test_every_role_sees_the_availability_section(
    person: str, user: int, request: pytest.FixtureRequest
) -> None:
    plant = portfolio(user)
    who: User = request.getfixturevalue(person)

    response = plant_page(who, plant)

    assert response.status_code == 200
    assert "<h2" in section_of(response)
    assert "Availability" in words(section_of(response))


def test_the_section_sits_between_the_facts_and_the_batches_table(
    tech: User, user: int
) -> None:
    html = text(plant_page(tech, portfolio(user)))

    section = html.index('<section id="availability"')
    batches = re.search(r"<h2[^>]*>\s*Batches\s*</h2>", html)

    assert batches is not None
    assert section < batches.start()


def test_an_available_plant_says_so_with_each_condition_met(
    tech: User, user: int
) -> None:
    plant = portfolio(user, minimum=10)
    spec_fixture(tech, plant)

    read = words(section_of(plant_page(tech, plant)))

    assert "Available to sell: Yes, 12 plants" in read
    assert "In the Portfolio Met" in read
    assert "At least 10 plants counted Met (12 counted)" in read
    assert "At least one batch counted Met (1 batch)" in read
    assert "Not met" not in read


def test_the_section_lists_exactly_the_batches_counted(tech: User, user: int) -> None:
    plant = portfolio(user, minimum=10)
    twelve, eight, five = spec_fixture(tech, plant)
    lab = plants_at(tech, plant, 3, location="lab")

    section = section_of(plant_page(tech, plant))

    linked = re.findall(r'href="/batches/(\d+)/"', section)
    assert sorted(map(int, linked)) == sorted([twelve, lab])
    assert str(eight) not in linked and str(five) not in linked
    read = words(section)
    assert f"PHL004 · B001 Nursery {P4} 12 plants" in read
    assert f"PHL004 · B004 Lab {P4} 3 plants" in read
    assert "Every other batch is in the list below." in read


def test_a_counted_batch_link_is_a_full_size_target(tech: User, user: int) -> None:
    plant = portfolio(user)
    batch = plants_at(tech, plant, 4)

    section = section_of(plant_page(tech, plant))

    link = re.search(rf'<a\b[^>]*href="/batches/{batch}/"[^>]*>', section)
    assert link is not None and "min-h-11" in link.group(0)


@pytest.mark.parametrize(
    ("status", "label"),
    [("collection", "Collection"), ("retired", "Retired"), ("candidate", "Candidate")],
)
def test_a_plant_not_in_the_portfolio_says_why(
    tech: User, user: int, status: str, label: str
) -> None:
    plant = plant_in(status, user)

    read = words(section_of(plant_page(tech, plant)))

    assert "Available to sell: No" in read
    assert f"Not in the Portfolio (status: {label})" in read
    assert "In the Portfolio Not met" in read


def test_a_plant_with_no_counted_batch_says_so(tech: User, user: int) -> None:
    plant = portfolio(user)
    plants_at(tech, plant, 9, stage="P2")

    read = words(section_of(plant_page(tech, plant)))

    assert "Available to sell: No" in read
    assert "No batch is counted." in read
    assert "At least one batch counted Not met" in read


def test_a_plant_below_its_minimum_says_how_many_are_needed(
    tech: User, user: int
) -> None:
    plant = portfolio(user, minimum=10)
    plants_at(tech, plant, 6)

    read = words(section_of(plant_page(tech, plant)))

    assert "Available to sell: No" in read
    assert "Only 6 plants counted; 10 are needed" in read
    assert "At least 10 plants counted Not met (6 counted)" in read


def test_the_plant_page_s_queries_do_not_grow_with_counted_batches(
    tech: User, user: int
) -> None:
    """Design §4.2: the section's batches come from the same read as the sum."""
    plant = portfolio(user)
    plants_at(tech, plant, 2)
    plant_page(tech, plant)  # warm the session
    with CaptureQueriesContext(connection) as one:
        plant_page(tech, plant)
    for _ in range(5):
        plants_at(tech, plant, 2)

    with CaptureQueriesContext(connection) as six:
        response = plant_page(tech, plant)

    assert len(re.findall(r'href="/batches/\d+/"', section_of(response))) == 6
    assert len(six) == len(one)


@pytest.mark.parametrize(
    ("flag", "label"),
    [
        ("meets_minimum", "At least 1 plant"),
        ("has_counted_batch", "At least one batch"),
    ],
)
def test_a_condition_s_met_comes_from_the_service(
    tech: User,
    user: int,
    monkeypatch: pytest.MonkeyPatch,
    flag: str,
    label: str,
) -> None:
    """G4 (AC8): the page repeats no condition, so it follows the service's."""
    plant = portfolio(user)
    plants_at(tech, plant, 12)
    monkeypatch.setattr(SellableDetail, flag, property(lambda _: False))

    section = words(section_of(plant_page(tech, plant)))

    assert re.search(rf"{label} [^()]*Not met", section)
