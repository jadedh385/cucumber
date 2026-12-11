"""U0.10a AC6, AC7 with something waiting: found on staging at U3.4a G5.

A fresh local database has nothing to open from the review queue or the
empty-batch list, so test_menu and test_phone_fit never see those links.
Here one entry more than a queue page waits and a batch is empty but open.
It adds events, so it runs against the local live server only.
"""

import uuid

import pytest
from playwright.sync_api import Page

from cucumber.accounts.permissions import Role
from cucumber.batches.services import start_batch
from cucumber.batches.tests.conftest import a_start
from cucumber.core.tests.rows import as_system, make_plant, run
from cucumber.core.tests.stock import make_staff, restore_reference_rows
from cucumber.events.entries import LogEntry, log_entry
from cucumber.events.reviews import REVIEW_MAX_ITEMS
from cucumber.media.tests.support import restore_media_rows
from e2e.pages import (
    ONLY_WITH_DATA,
    is_staging,
    pages_for,
    pages_within_two_taps,
    sign_in_as,
)
from e2e.test_phone_fit import problems_on

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def as_admin_with_work_waiting(
    site_url: str, page: Page, account: tuple[str, str]
) -> Page:
    if is_staging(site_url):
        pytest.skip("adds events: runs against the local live server only")
    restore_reference_rows()
    restore_media_rows()
    with as_system():
        run("""
            INSERT INTO reasons (code, label, applies_to, active)
                VALUES ('out_given_away', 'Given away', 'out', true)
                ON CONFLICT DO NOTHING;
        """)
    sign_in_as(Role.ADMIN, page, site_url, account)
    tech = make_staff("tech_other", "tech")
    plant = make_plant(tech.pk)
    [batch] = start_batch(uuid.uuid4(), tech, plant, a_start()).batch_ids
    everything = LogEntry("out", a_start().qty, reason_code="out_given_away")
    log_entry(uuid.uuid4(), tech, batch, everything)
    for _ in range(REVIEW_MAX_ITEMS):  # with the two above: a second queue page
        log_entry(uuid.uuid4(), tech, batch, LogEntry("count", 0))
    # Open stock, so the Dashboard has a stage row to open (/metrics/now/).
    start_batch(uuid.uuid4(), tech, plant, a_start())
    return page


def test_pages_with_work_waiting_are_expected_and_fit_a_phone(
    as_admin_with_work_waiting: Page, site_url: str
) -> None:
    page = as_admin_with_work_waiting

    reached = pages_within_two_taps(page, site_url)

    assert set(reached) >= ONLY_WITH_DATA
    # A plant exists here, so its page is reached too.
    assert set(reached) - ONLY_WITH_DATA == pages_for(Role.ADMIN) | {"/plants/<id>/"}
    assert [
        found
        for path in reached.values()
        for found in problems_on(page, site_url, path)
    ] == []
