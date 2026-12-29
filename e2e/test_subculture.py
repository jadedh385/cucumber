"""U1.5 AC13, AC14, AC18, design §5, §9: a subculture one-handed, 375 × 812.

A Tech opens a Lab batch, taps Subculture, fills the form with one
contaminated vessel kept, checks, saves, then opens the quarantined batch and
releases it. Subculture is two taps from the batch page; no sideways scroll,
44 px targets on every page. It adds events, so it runs against the local
live server only.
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


def test_a_tech_subcultures_with_one_kept_and_releases_it(
    as_tech: Page, site_url: str
) -> None:
    page = as_tech
    starter = make_staff("tech_other", "tech")
    [batch] = start_batch(
        uuid.uuid4(), starter, make_plant(starter.pk), a_start()
    ).batch_ids
    page.goto(f"{site_url}/batches/{batch}/")
    fits_one_hand(page)

    tap(page, page.get_by_role("link", name="Subculture"))
    expect(page.get_by_text("Units taken (vessels)")).to_be_visible()
    fits_one_hand(page)
    page.locator(field("taken")).fill("6")
    page.locator(field("children")).fill("5")
    page.locator(field("per_child")).fill("3")
    page.locator(f"{field('count_unit')}[value=plant]").check()
    page.locator(field("container_type")).select_option("jar")
    page.locator(field("media_code")).select_option("M001")
    page.locator(field("stage")).select_option("P1")
    page.locator(field("kept")).fill("1")
    tap(page, page.get_by_role("button", name="Check"))
    expect(
        page.get_by_text(re.compile(r"6 vessels taken: 5 used.*1 kept"))
    ).to_be_visible()
    fits_one_hand(page)
    tap(page, page.get_by_role("button", name="Save"))
    expect(
        page.get_by_text(re.compile(r"Subculture saved\..* holds 6 vessels"))
    ).to_be_visible()
    fits_one_hand(page)

    held = Batch.objects.get(parent_batch_id=batch, origin="quarantine")
    page.goto(f"{site_url}/batches/{held.pk}/")
    expect(page.get_by_text("Quarantined").first).to_be_visible()
    tap(page, page.get_by_role("link", name="Release"))
    expect(page.get_by_role("heading", name=re.compile("Release"))).to_be_visible()
    fits_one_hand(page)
    tap(page, page.get_by_role("button", name="Check"))
    expect(page.get_by_text(re.compile(r"Its count stays 1 vessel"))).to_be_visible()
    tap(page, page.get_by_role("button", name="Save"))
    expect(page.get_by_text(re.compile(r"released\."))).to_be_visible()
    fits_one_hand(page)


def test_u5_11_a_tech_records_cuttings_and_the_parent_keeps_its_units(
    as_tech: Page, site_url: str
) -> None:
    page = as_tech
    starter = make_staff("tech_other", "tech")
    [batch] = start_batch(
        uuid.uuid4(), starter, make_plant(starter.pk), a_start()
    ).batch_ids
    page.goto(f"{site_url}/batches/{batch}/subculture/")
    expect(page.get_by_text("0 if the plants stay in this batch")).to_be_visible()
    fits_one_hand(page)
    page.locator(field("taken")).fill("0")
    page.locator(field("children")).fill("3")
    page.locator(field("per_child")).fill("10")
    page.locator(f"{field('count_unit')}[value=plant]").check()
    page.locator(field("container_type")).select_option("jar")
    page.locator(field("media_code")).select_option("M001")
    page.locator(field("stage")).select_option("P1")
    tap(page, page.get_by_role("button", name="Check"))
    expect(page.get_by_text(re.compile(r"keeps its 12 vessels"))).to_be_visible()
    fits_one_hand(page)
    tap(page, page.get_by_role("button", name="Save"))
    expect(
        page.get_by_text(re.compile(r"Subculture saved\..* holds 12 vessels"))
    ).to_be_visible()
    fits_one_hand(page)

    assert Batch.objects.get(pk=batch).live_count == 12
    made = Batch.objects.filter(parent_batch_id=batch)
    assert [each.live_count for each in made] == [10, 10, 10]
