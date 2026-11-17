"""U1.4b AC13, AC19, design §5, §9: fixing an entry one-handed, 375 × 812.

A Supervisor opens a batch, taps a Count in the history, corrects it (check
step, then save), then taps an Out and voids it. Void and Correct are two
taps from the batch page; no sideways scroll, 44 px targets on every page. It
adds events, so it runs against the local live server only.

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


def field(name: str) -> str:
    return f"main [name={name}]"


def history_row(page: Page, action: str):  # type: ignore[no-untyped-def]
    """The link to the event page, in the history row of this action.

    The kit links a row's main cell (the When), so find the row, then its link.
    """
    row = page.locator("main tbody tr").filter(has_text=action).first
    return row.locator("a[href*='/events/']")


def test_a_supervisor_corrects_a_count_and_voids_an_out_from_the_history(
    as_supervisor: Page, site_url: str
) -> None:
    page = as_supervisor
    tech = make_staff("tech_other", "tech")
    [batch] = start_batch(uuid.uuid4(), tech, make_plant(tech.pk), a_start()).batch_ids
    log_entry(uuid.uuid4(), tech, batch, LogEntry("count", 8))
    log_entry(
        uuid.uuid4(), tech, batch, LogEntry("out", 2, reason_code="out_given_away")
    )
    page.goto(f"{site_url}/batches/{batch}/")
    fits_one_hand(page)
    expect(page.get_by_text("Not checked").first).to_be_visible()

    tap(page, history_row(page, "Count"))
    expect(page.get_by_text("Not checked").first).to_be_visible()  # U1.8 F18
    fits_one_hand(page)
    tap(page, page.get_by_role("link", name="Correct"))
    page.locator(field("qty")).fill("9")
    page.locator(field("reason_code")).select_option("correction_wrong_quantity")
    fits_one_hand(page)
    tap(page, page.get_by_role("button", name="Check"))
    expect(page.get_by_text(re.compile(r"8 → 9 vessels"))).to_be_visible()
    fits_one_hand(page)
    tap(page, page.get_by_role("button", name="Save"))
    expect(
        page.get_by_text(re.compile(r"Entry corrected\. .* holds 7 vessels"))
    ).to_be_visible()

    tap(page, history_row(page, "Out"))
    tap(page, page.get_by_role("link", name="Void"))
    page.locator(field("reason_code")).select_option("void_wrong_batch")
    tap(page, page.get_by_role("button", name="Check"))
    expect(
        page.get_by_text(re.compile(r"It will hold 9 vessels \(now 7\)"))
    ).to_be_visible()
    fits_one_hand(page)
    tap(page, page.get_by_role("button", name="Save"))
    expect(
        page.get_by_text(re.compile(r"Entry voided\. .* holds 9 vessels"))
    ).to_be_visible()
    fits_one_hand(page)
