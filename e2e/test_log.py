"""U1.4a AC1, AC9, AC19, design §5, §9: logging one-handed, 375 × 812.

A Supervisor opens a batch, logs a Sale (check step, then save), a Count and
an Out, and sees each in the history with its week and detail. No sideways
scroll, 44 px targets on every page. It adds events, so it runs against the
local live server only.

Red until G3: the batch page has no log buttons yet.
"""

import re
import uuid

import pytest
from playwright.sync_api import Page, expect

from cucumber.accounts.permissions import Role
from cucumber.batches.services import start_batch
from cucumber.batches.tests.conftest import a_start
from cucumber.core.dates import bangkok_today, week_words
from cucumber.core.tests.rows import as_system, make_plant, run
from cucumber.core.tests.stock import make_staff, restore_reference_rows
from e2e.pages import fits_the_phone, is_staging, sign_in_as, small_targets, tap

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def as_supervisor(site_url: str, page: Page, account: tuple[str, str]) -> Page:
    if is_staging(site_url):
        pytest.skip("adds events: runs against the local live server only")
    restore_reference_rows()
    with as_system():
        run("""
            INSERT INTO reasons (code, label, applies_to, active)
                VALUES ('out_given_away', 'Given away', 'out', true)
                ON CONFLICT DO NOTHING;
            INSERT INTO sale_channels (code, label, active)
                VALUES ('shopify', 'Shopify', true)
                ON CONFLICT DO NOTHING;
        """)
    sign_in_as(Role.SUPERVISOR, page, site_url, account)
    return page


def fits_one_hand(page: Page) -> None:
    fits_the_phone(page)
    assert small_targets(page) == []


def field(name: str) -> str:
    return f"main [name={name}]"


def test_a_supervisor_logs_a_sale_a_count_and_an_out(
    as_supervisor: Page, site_url: str
) -> None:
    page = as_supervisor
    tech = make_staff("tech_other", "tech")
    plant = make_plant(tech.pk)
    [batch] = start_batch(uuid.uuid4(), tech, plant, a_start()).batch_ids
    page.goto(f"{site_url}/batches/{batch}/")
    fits_one_hand(page)

    tap(page, page.get_by_role("link", name="Sale", exact=True))
    expect(page.get_by_text("Holds 12 vessels")).to_be_visible()
    fits_one_hand(page)
    page.locator(field("qty")).fill("3")
    page.locator(field("sale_channel")).select_option("shopify")
    page.locator(field("order_id")).fill("SO-1042")
    tap(page, page.get_by_role("button", name="Check"))
    expect(
        page.get_by_text(re.compile(r"3 vessels will be sold from .* B001"))
    ).to_be_visible()
    fits_one_hand(page)
    tap(page, page.get_by_role("button", name="Save"))
    expect(page.get_by_text("Sold: 3 vessels, Shopify, SO-1042")).to_be_visible()
    expect(page.get_by_text(week_words(bangkok_today())).first).to_be_visible()
    fits_one_hand(page)

    tap(page, page.get_by_role("link", name="Count", exact=True))
    page.locator(field("qty")).fill("8")
    tap(page, page.get_by_role("button", name="Check"))
    expect(page.get_by_text(re.compile(r"counted at 8 vessels"))).to_be_visible()
    tap(page, page.get_by_role("button", name="Save"))
    expect(page.get_by_text(re.compile(r"1 fewer"))).to_be_visible()

    tap(page, page.get_by_role("link", name="Out", exact=True))
    page.locator(field("qty")).fill("2")
    page.locator(field("reason_code")).select_option("out_given_away")
    tap(page, page.get_by_role("button", name="Check"))
    tap(page, page.get_by_role("button", name="Save"))
    expect(
        page.get_by_text(re.compile(r"2 vessels taken out of .* It holds 6 vessels"))
    ).to_be_visible()
    fits_one_hand(page)


def test_too_many_says_only_n_left_under_the_field(
    as_supervisor: Page, site_url: str
) -> None:
    page = as_supervisor
    tech = make_staff("tech_other", "tech")
    [batch] = start_batch(uuid.uuid4(), tech, make_plant(tech.pk), a_start()).batch_ids
    page.goto(f"{site_url}/batches/{batch}/out/")

    page.locator(field("qty")).fill("13")
    page.locator(field("reason_code")).select_option("out_given_away")
    tap(page, page.get_by_role("button", name="Check"))

    expect(page.get_by_text("Only 12 vessels left.")).to_be_visible()
    fits_one_hand(page)
