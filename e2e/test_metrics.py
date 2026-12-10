"""U5.1a AC1, AC7, design §5: Home → Metrics → a figure → the batch, on a
phone, 375 × 812. It adds rows, so it runs against the local live server only.
"""

import re
import uuid

import pytest
from playwright.sync_api import Page, expect

from cucumber.accounts.permissions import Role
from cucumber.batches.services import start_batch
from cucumber.batches.tests.conftest import a_start
from cucumber.core.tests.rows import make_plant
from cucumber.core.tests.stock import make_staff, restore_reference_rows
from e2e.pages import fits_the_phone, is_staging, sign_in_as, small_targets, tap

pytestmark = pytest.mark.django_db(transaction=True)


def fits_one_hand(page: Page) -> None:
    fits_the_phone(page)
    assert small_targets(page) == []


def test_a_figure_is_followed_down_to_a_batch(
    site_url: str, page: Page, account: tuple[str, str]
) -> None:
    if is_staging(site_url):
        pytest.skip("adds batches: runs against the local live server only")
    restore_reference_rows()
    tech = make_staff("tech_other", "tech")
    plant = make_plant(tech.pk)
    [batch] = start_batch(uuid.uuid4(), tech, plant, a_start()).batch_ids
    sign_in_as(Role.SUPERVISOR, page, site_url, account)

    tap(page, page.locator("main").get_by_role("link", name="Metrics"))  # Home tile
    expect(page).to_have_url(f"{site_url}/metrics/")
    fits_one_hand(page)

    tap(page, page.get_by_role("link", name="Plant", exact=True))  # U5.3: a tab
    expect(page).to_have_url(re.compile(r"/metrics/\?by=plant"))
    fits_one_hand(page)

    tap(page, page.locator("main table a").first)
    expect(page).to_have_url(re.compile(r"/metrics/batches/\?"))
    expect(page.get_by_text("Total")).to_be_visible()
    fits_one_hand(page)

    tap(page, page.locator("main table a").first)
    expect(page).to_have_url(f"{site_url}/batches/{batch}/")
