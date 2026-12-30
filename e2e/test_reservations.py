"""U5.7 AC12, AC13, design §5, §9: reserve, sell, gone, on a phone, 375 × 812.

A Supervisor reserves plants for an order from the plant's page, sees them on
the Reservations page, packs the order, and the reservation is gone. It adds
rows, so it runs against the local live server only.
"""

import re

import pytest
from playwright.sync_api import Page, expect

from cucumber.accounts.permissions import Role
from cucumber.batches.tests.available_stock import plants_at, portfolio
from cucumber.core.tests.stock import make_staff, restore_reference_rows
from cucumber.reservations.tests.support import switch
from e2e.pages import is_staging, sign_in_as, tap
from e2e.test_plants import fits_one_hand

pytestmark = pytest.mark.django_db(transaction=True)


def field(name: str) -> str:
    return f"main [name={name}]"


@pytest.fixture
def as_supervisor(site_url: str, page: Page, account: tuple[str, str]) -> Page:
    if is_staging(site_url):
        pytest.skip("adds rows: runs against the local live server only")
    restore_reference_rows()
    switch(on=True)
    sign_in_as(Role.SUPERVISOR, page, site_url, account)
    return page


def reserve_five(page: Page) -> None:
    """From the plant's page: Reserve, check, save, and back."""
    tap(page, page.get_by_role("link", name="Reserve", exact=True))
    expect(page.get_by_role("heading", name="Reserve PHL004")).to_be_visible()
    fits_one_hand(page)
    page.locator(field("sale_channel")).select_option("shopify")
    page.locator(field("order_id")).fill("SO-112")
    page.locator(field("qty")).fill("5")
    tap(page, page.get_by_role("button", name="Check"))
    expect(page.get_by_text("5 plants of PHL004 will be reserved")).to_be_visible()
    fits_one_hand(page)
    tap(page, page.get_by_role("button", name="Save"))
    expect(page.get_by_text("5 plants reserved on PHL004")).to_be_visible()


def test_an_order_is_reserved_then_packed_and_its_reservation_is_gone(
    as_supervisor: Page, site_url: str
) -> None:
    page = as_supervisor
    tech = make_staff("tech_other", "tech")
    plant = portfolio(tech.pk)
    batch = plants_at(tech, plant, 12)

    page.goto(f"{site_url}/plants/{plant}/")
    reserve_five(page)
    expect(page.locator("section#availability")).to_contain_text(
        "Yes, 7 plants (5 reserved)"
    )
    fits_one_hand(page)

    page.goto(site_url)
    tap(page, page.locator('main a[href="/reservations/"]'))
    expect(page.get_by_text("Shopify, order SO-112")).to_be_visible()
    fits_one_hand(page)

    page.goto(f"{site_url}/batches/{batch}/sale/")
    expect(page.locator("section#reservations")).to_contain_text("SO-112")
    page.locator(field("qty")).fill("5")
    page.locator(field("sale_channel")).select_option("shopify")
    page.locator(field("order_id")).fill("so-112")
    tap(page, page.get_by_role("button", name="Check"))
    tap(page, page.get_by_role("button", name="Save"))
    expect(page).to_have_url(re.compile(rf"/batches/{batch}/$"))

    page.goto(f"{site_url}/reservations/")
    expect(page.get_by_text("No open reservations.")).to_be_visible()
    page.goto(f"{site_url}/plants/{plant}/")
    expect(page.locator("section#availability")).to_contain_text(
        "Available to sell: Yes, 7 plants"
    )


def test_a_cancelled_order_is_released_from_the_list(
    as_supervisor: Page, site_url: str
) -> None:
    page = as_supervisor
    tech = make_staff("tech_other", "tech")
    plant = portfolio(tech.pk)
    page.goto(f"{site_url}/plants/{plant}/")
    reserve_five(page)  # no stock yet: allowed, and short (F8)

    page.goto(f"{site_url}/reservations/")
    expect(page.get_by_text("Short by 5")).to_be_visible()
    tap(page, page.get_by_role("link", name="Release", exact=True))
    expect(page.locator(field("qty"))).to_have_value("5")
    fits_one_hand(page)
    page.locator(field("reason")).select_option("cancelled")
    tap(page, page.get_by_role("button", name="Check"))
    tap(page, page.get_by_role("button", name="Save"))

    expect(page.get_by_text("5 plants released from order SO-112.")).to_be_visible()
    expect(page.get_by_text("No open reservations.")).to_be_visible()
