"""U2.1 AC13, design §5.2: the line page on a 375 × 812 phone, never scrolling
sideways, and the batch page's "Line of …" link leads to it. It adds batches,
so it runs against the local live server only. Red until G3.
"""

import pytest
from playwright.sync_api import Page, expect

from cucumber.accounts.permissions import Role
from cucumber.batches.tests.line_stock import built_line, contaminate
from cucumber.core.tests.rows import make_plant
from cucumber.core.tests.stock import make_staff, restore_reference_rows
from e2e.pages import is_staging, loaded, sign_in_as, small_targets, tap

pytestmark = pytest.mark.django_db(transaction=True)

SECTIONS = ["Stages", "Now", "Contamination", "Timeline"]


def no_sideways_scroll(page: Page) -> None:
    sizes = loaded(page).evaluate(
        "[document.documentElement.scrollWidth, document.documentElement.clientWidth]"
    )
    assert sizes[0] <= sizes[1], f"scrolls sideways: {sizes}"
    assert small_targets(page) == []


def test_ac13_the_line_page_fits_a_phone(
    site_url: str, page: Page, account: tuple[str, str]
) -> None:
    if is_staging(site_url):
        pytest.skip("adds batches: runs against the local live server only")
    restore_reference_rows()
    tech = make_staff("tech_other", "tech")
    stock = built_line(tech, make_plant(tech.pk))
    contaminate(tech, stock.top, 3, note="white fuzz")
    page.set_viewport_size({"width": 375, "height": 812})
    sign_in_as(Role.SUPERVISOR, page, site_url, account)

    page.goto(f"{site_url}/batches/{stock.first_child}/")
    tap(page, page.locator("main").get_by_role("link", name="Line of", exact=False))
    expect(page).to_have_url(f"{site_url}/batches/{stock.top}/line/")
    for name in SECTIONS:
        expect(page.get_by_role("heading", name=name)).to_be_visible()
    expect(page.locator("main")).to_contain_text("white fuzz")
    no_sideways_scroll(page)

    page.goto(f"{site_url}/batches/{stock.first_child}/line/")
    expect(page).to_have_url(f"{site_url}/batches/{stock.top}/line/")  # F5
