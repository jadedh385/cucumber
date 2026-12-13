"""U5.3 AC9, AC8, design §5: Home → the Dashboard → a bar → its batches, on a
390 × 844 phone, never scrolling sideways. U5.8a AC6, AC7: the 12 vessels of 5
read "about 60 plants" all the way down, and the batch page still has the
vessels. It adds rows, so it runs against the local live server only.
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
from e2e.pages import is_staging, loaded, sign_in_as, small_targets, tap

pytestmark = pytest.mark.django_db(transaction=True)


def no_sideways_scroll(page: Page) -> None:
    sizes = loaded(page).evaluate(
        "[document.documentElement.scrollWidth, document.documentElement.clientWidth]"
    )
    assert sizes[0] <= sizes[1], f"scrolls sideways: {sizes}"
    assert small_targets(page) == []


def test_a_bar_is_followed_down_to_its_batches(
    site_url: str, page: Page, account: tuple[str, str]
) -> None:
    if is_staging(site_url):
        pytest.skip("adds batches: runs against the local live server only")
    restore_reference_rows()
    tech = make_staff("tech_other", "tech")
    plant = make_plant(tech.pk)
    [batch] = start_batch(uuid.uuid4(), tech, plant, a_start()).batch_ids
    page.set_viewport_size({"width": 390, "height": 844})
    sign_in_as(Role.SUPERVISOR, page, site_url, account)

    tap(page, page.locator("main").get_by_role("link", name="Metrics"))  # Home tile
    expect(page).to_have_url(f"{site_url}/metrics/")
    expect(page.get_by_role("heading", name="Units in each stage now")).to_be_visible()
    expect(page.locator("#chart-now")).to_contain_text("about 60 plants")
    no_sideways_scroll(page)

    tap(page, page.locator("#chart-now a[href^='/metrics/now/']").first)
    expect(page).to_have_url(re.compile(r"/metrics/now/\?"))
    expect(page.locator("main")).to_contain_text("about 60 plants")
    no_sideways_scroll(page)

    tap(page, page.locator(f"main a[href='/batches/{batch}/']"))
    expect(page).to_have_url(f"{site_url}/batches/{batch}/")
    expect(page.locator("main")).to_contain_text("12 vessels")
    expect(page.locator("main")).to_contain_text("about 60 plants")
    no_sideways_scroll(page)
