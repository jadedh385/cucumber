"""U1.6 AC16, AC17, design §5, §9: a stage change and a transfer one-handed,
375 × 812.

A Tech opens a Lab batch, changes its stage, then transfers part of it to the
Nursery as a new batch. Each page is one tap from the batch page; no sideways
scroll, 44 px targets on every page. It adds events, so it runs against the
local live server only.
"""

import re
import uuid

import pytest
from playwright.sync_api import Page, expect

from cucumber.accounts.permissions import Role
from cucumber.batches.models import Batch
from cucumber.batches.services import start_batch
from cucumber.batches.tests.conftest import a_start
from cucumber.core.tests.rows import make_plant
from cucumber.core.tests.stock import make_staff, restore_reference_rows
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


def field(name: str) -> str:
    return f"main [name={name}]"


def test_a_tech_changes_a_stage_then_transfers_part_of_the_batch(
    as_tech: Page, site_url: str
) -> None:
    page = as_tech
    starter = make_staff("tech_other", "tech")
    [batch] = start_batch(
        uuid.uuid4(), starter, make_plant(starter.pk), a_start(qty=24)
    ).batch_ids
    page.goto(f"{site_url}/batches/{batch}/")
    fits_one_hand(page)

    tap(page, page.get_by_role("link", name="Change stage"))
    expect(page.get_by_role("heading", name=re.compile("Change stage"))).to_be_visible()
    fits_one_hand(page)
    page.locator(field("stage")).select_option("A1")
    tap(page, page.get_by_role("button", name="Check"))
    expect(page.get_by_text(re.compile(r"24 vessels: P2 → A1"))).to_be_visible()
    fits_one_hand(page)
    tap(page, page.get_by_role("button", name="Save"))
    expect(page.get_by_text(re.compile(r"Stage changed:.* is at A1"))).to_be_visible()
    fits_one_hand(page)

    tap(page, page.get_by_role("link", name="Transfer"))
    expect(page.get_by_text("How many (vessels)")).to_be_visible()
    fits_one_hand(page)
    page.locator(field("qty")).fill("10")
    page.locator(field("stage")).select_option("A1")
    tap(page, page.get_by_role("button", name="Check"))
    expect(
        page.get_by_text(
            re.compile(r"10 vessels from .* to a new batch at the Nursery")
        )
    ).to_be_visible()
    fits_one_hand(page)
    tap(page, page.get_by_role("button", name="Save"))
    expect(
        page.get_by_text(re.compile(r"Transfer saved\..* holds 14 vessels"))
    ).to_be_visible()
    fits_one_hand(page)

    new = Batch.objects.get(parent_batch_id=batch, origin="transfer")
    assert (new.live_count, new.location_id, new.stage_id) == (10, "nursery", "A1")
