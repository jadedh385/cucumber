"""U5.1b AC7, design §5: Home → Metrics → Multiplication → a line → the batch,
on a phone, 375 × 812. It adds rows, so it runs against the local live server
only.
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
from cucumber.events.subculture import session_batches, subculture_session
from cucumber.events.tests.test_subculture_services import a_session
from e2e.pages import SMALLEST_TARGET, fits_the_phone, is_staging, sign_in_as, tap
from e2e.test_metrics import fits_one_hand

pytestmark = pytest.mark.django_db(transaction=True)


def test_a_factor_is_followed_down_to_its_batch(
    site_url: str, page: Page, account: tuple[str, str]
) -> None:
    if is_staging(site_url):
        pytest.skip("adds batches: runs against the local live server only")
    restore_reference_rows()
    tech = make_staff("tech_other", "tech")
    plant = make_plant(tech.pk)
    [batch] = start_batch(uuid.uuid4(), tech, plant, a_start()).batch_ids
    session = a_session(count_unit="vessel", children=1)
    subculture_session(uuid.uuid4(), tech, batch, session)
    sign_in_as(Role.SUPERVISOR, page, site_url, account)

    main = page.locator("main")
    tap(page, main.get_by_role("link", name="Metrics"))  # Home tile
    tap(page, main.get_by_role("link", name="Multiplication"))
    expect(page).to_have_url(re.compile(r"/metrics/\?by=factor$"))
    fits_one_hand(page)

    tap(page, page.locator("main table a").first)
    expect(page).to_have_url(re.compile(r"/metrics/batches/\?by=factor"))
    expect(page.get_by_text("Total")).to_be_visible()
    fits_one_hand(page)

    tap(page, page.locator("main table a").first)
    expect(page).to_have_url(f"{site_url}/batches/{batch}/")


def test_the_batch_that_reached_saleable_opens_on_a_phone(
    site_url: str, page: Page, account: tuple[str, str]
) -> None:
    if is_staging(site_url):
        pytest.skip("adds batches: runs against the local live server only")
    restore_reference_rows()
    tech = make_staff("tech_other", "tech")
    plant = make_plant(tech.pk)
    [top] = start_batch(uuid.uuid4(), tech, plant, a_start()).batch_ids
    session = a_session(count_unit="vessel", children=1, stage_code="P4")
    operation = uuid.uuid4()
    subculture_session(operation, tech, top, session)
    [child] = session_batches(operation)
    sign_in_as(Role.SUPERVISOR, page, site_url, account)

    page.goto(f"{site_url}/metrics/?by=saleable")
    tap(page, page.locator("main table a").first)
    expect(page).to_have_url(re.compile(r"/metrics/batches/\?by=saleable"))
    # `fits_one_hand` expects one link a card, so the second is measured here.
    fits_the_phone(page)
    reached = page.locator("main table tbody td:not(.kit-main) a")
    box = reached.bounding_box()
    assert box is not None and box["height"] >= SMALLEST_TARGET
    tap(page, reached)

    expect(page).to_have_url(f"{site_url}/batches/{child.pk}/")
