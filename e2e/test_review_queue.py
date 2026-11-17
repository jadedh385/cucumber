"""U1.8 AC16, AC17, AC12, design §5, §9: the weekly check one-handed, 375 × 812.

A Supervisor opens Review from the home link, ticks two entries, marks them
checked, then opens Correct on a third and comes back to the same page. No
sideways scroll and 44 px targets on every step. It adds events, so it runs
against the local live server only.

Red until G3: there is no home link and no page.
"""

import re
import uuid

import pytest
from playwright.sync_api import Page, expect

from cucumber.accounts.permissions import Role
from cucumber.batches.services import start_batch
from cucumber.batches.tests.conftest import a_start
from cucumber.core.tests.rows import as_system, make_plant, run
from cucumber.core.tests.stock import make_staff, restore_reference_rows
from cucumber.events.entries import LogEntry, log_entry
from cucumber.events.models import EventReview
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
        """)
    sign_in_as(Role.SUPERVISOR, page, site_url, account)
    return page


def fits_one_hand(page: Page) -> None:
    fits_the_phone(page)
    assert small_targets(page) == []


def test_a_supervisor_checks_two_and_corrects_a_third_from_the_queue(
    as_supervisor: Page, site_url: str
) -> None:
    page = as_supervisor
    tech = make_staff("tech_other", "tech")
    [batch] = start_batch(uuid.uuid4(), tech, make_plant(tech.pk), a_start()).batch_ids
    for qty in (1, 2):
        log_entry(
            uuid.uuid4(),
            tech,
            batch,
            LogEntry("out", qty, reason_code="out_given_away"),
        )
    [count] = log_entry(uuid.uuid4(), tech, batch, LogEntry("count", 8)).event_ids
    page.goto(f"{site_url}/")

    tap(page, page.get_by_role("link", name=re.compile("Waiting for review · 4")))
    expect(page.get_by_text(re.compile(r"4 match · 4 waiting"))).to_be_visible()
    fits_one_hand(page)
    boxes = page.locator("main input[name=item]")
    tap(page, boxes.nth(0))
    tap(page, boxes.nth(1))
    tap(page, page.get_by_role("button", name=re.compile("Mark ticked")))
    expect(page.get_by_text("2 checked.")).to_be_visible()
    fits_one_hand(page)

    tap(page, page.locator(f"main a[href*='/events/{count}/correct/']"))
    page.locator("main [name=qty]").fill("9")
    page.locator("main [name=reason_code]").select_option("correction_wrong_quantity")
    tap(page, page.get_by_role("button", name="Check"))
    tap(page, page.get_by_role("button", name="Save"))
    page.wait_for_url(re.compile(r"/review/"))
    expect(page.get_by_text(re.compile(r"1 match · 1 waiting"))).to_be_visible()
    fits_one_hand(page)

    assert EventReview.objects.filter(event_id=count).exists()
