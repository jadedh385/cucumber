"""U5.2 design §5, §10: Plants → a plant → a batch counted toward what can be
sold, on a phone, 375 × 812. It adds rows, so it runs against the local live
server only.
"""

import re

import pytest
from playwright.sync_api import Page, expect

from cucumber.accounts.permissions import Role
from cucumber.batches.tests.available_stock import plants_at, portfolio
from cucumber.core.tests.stock import make_staff, restore_reference_rows
from e2e.pages import is_staging, sign_in_as, tap
from e2e.test_plants import fits_one_hand

pytestmark = pytest.mark.django_db(transaction=True)


def test_a_counted_batch_is_followed_from_the_plants_list(
    site_url: str, page: Page, account: tuple[str, str]
) -> None:
    if is_staging(site_url):
        pytest.skip("adds batches: runs against the local live server only")
    restore_reference_rows()
    tech = make_staff("tech_other", "tech")
    plant = portfolio(tech.pk)
    batch = plants_at(tech, plant, 12)
    sign_in_as(Role.READ_ONLY, page, site_url, account)

    page.goto(f"{site_url}/plants/")
    expect(page.locator("main")).to_contain_text("Yes · 12 plants")
    fits_one_hand(page)

    tap(page, page.locator(f'main a[href="/plants/{plant}/"]').first)
    section = page.locator("section#availability")
    expect(section).to_contain_text("Available to sell: Yes, 12 plants")
    fits_one_hand(page)

    tap(page, section.locator(f'a[href="/batches/{batch}/"]'))
    expect(page).to_have_url(re.compile(rf"/batches/{batch}/$"))
