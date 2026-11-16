"""U1.7 AC15, AC16, design §5, §9: the Collection count one-handed, 375 × 812.

A Tech opens the count sheet from its home tile, types two counts, checks the
differences and saves. No sideways scroll, 44 px targets on every step, the
number keypad on the count fields. It adds events, so it runs against the
local live server only.

Red until G3: there is no tile and no page.
"""

import re
import uuid

import pytest
from playwright.sync_api import Page, expect

from cucumber.accounts.permissions import Role
from cucumber.batches.services import start_batch
from cucumber.batches.tests.conftest import a_start
from cucumber.core.tests.rows import make_plant
from cucumber.core.tests.stock import live_count, make_staff, restore_reference_rows
from e2e.pages import fits_the_phone, is_staging, sign_in_as, small_targets, tap

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def as_tech(site_url: str, page: Page, account: tuple[str, str]) -> Page:
    if is_staging(site_url):
        pytest.skip("adds events: runs against the local live server only")
    restore_reference_rows()
    sign_in_as(Role.TECH, page, site_url, account)
    return page


def fits_one_hand(page: Page) -> None:
    fits_the_phone(page)
    assert small_targets(page) == []


def test_a_tech_counts_two_batches_from_the_home_tile(
    as_tech: Page, site_url: str
) -> None:
    page = as_tech
    starter = make_staff("tech_other", "tech")
    plant = make_plant(starter.pk)  # a Collection plant
    lab, nursery = (
        start_batch(uuid.uuid4(), starter, plant, start).batch_ids[0]
        for start in (
            a_start(qty=24),
            a_start(location_code="nursery", stage_code="A1", qty=40),
        )
    )
    page.goto(f"{site_url}/")

    tap(page, page.get_by_role("link", name=re.compile("Collection count")))
    expect(
        page.get_by_role("heading", name=re.compile("Collection count"))
    ).to_be_visible()
    fits_one_hand(page)
    lab_field = page.locator(f"main [name=count-{lab}]")
    expect(lab_field).to_have_attribute("inputmode", "numeric")
    lab_field.fill("20")
    page.locator(f"main [name=count-{nursery}]").fill("40")
    tap(page, page.get_by_role("button", name="Check"))
    expect(page.get_by_text(re.compile(r"2 counts on"))).to_be_visible()
    expect(page.get_by_text(re.compile(r"24 → 20 vessels"))).to_be_visible()
    fits_one_hand(page)
    tap(page, page.get_by_role("button", name="Save"))
    expect(page.get_by_text("2 counts saved.")).to_be_visible()
    fits_one_hand(page)

    assert (live_count(lab), live_count(nursery)) == (20, 40)
