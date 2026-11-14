"""U1.4b G5: pictures of the event, Void and Correct pages and a log page with
"Done by", at 375 px and 1280 px, local only.

Not collected by the normal run (the name is not `test_*`). Run it by hand:

    SHOTS_FOLDER=docs/roadmap/units/u1.4b-g5-screenshots \\
        .venv/bin/pytest e2e/shots_u1_4b.py --no-cov -p no:cacheprovider
"""

import os
import uuid
from pathlib import Path

import pytest
from playwright.sync_api import Page

from cucumber.accounts.permissions import Role
from cucumber.batches.services import start_batch
from cucumber.batches.tests.conftest import a_start
from cucumber.core.tests.rows import as_system, make_plant, run
from cucumber.core.tests.stock import make_staff, restore_reference_rows
from cucumber.events.entries import LogEntry, log_entry
from e2e.pages import sign_in_as

pytestmark = pytest.mark.django_db(transaction=True)

SIZES = {"375": (375, 812), "1280": (1280, 800)}
FOLDER = Path(os.environ.get("SHOTS_FOLDER", "shots-u1.4b"))


def shoot(page: Page, width: str, name: str) -> None:
    FOLDER.mkdir(parents=True, exist_ok=True)
    page.wait_for_load_state("networkidle")
    page.screenshot(path=str(FOLDER / f"{name}-{width}.png"), full_page=True)


@pytest.mark.parametrize("width", list(SIZES))
def test_shots(width: str, page: Page, site_url: str, account: tuple[str, str]) -> None:
    restore_reference_rows()
    with as_system():
        run("""
            INSERT INTO reasons (code, label, applies_to, active)
                VALUES ('out_given_away', 'Given away', 'out', true)
                ON CONFLICT DO NOTHING;
        """)
    sign_in_as(Role.ADMIN, page, site_url, account)
    page.set_viewport_size({"width": SIZES[width][0], "height": SIZES[width][1]})
    tech = make_staff(f"shots_{width}", "tech")
    [batch] = start_batch(uuid.uuid4(), tech, make_plant(tech.pk), a_start()).batch_ids
    log_entry(uuid.uuid4(), tech, batch, LogEntry("count", 8))
    log_entry(
        uuid.uuid4(), tech, batch, LogEntry("out", 2, reason_code="out_given_away")
    )

    page.goto(f"{site_url}/batches/{batch}/")
    shoot(page, width, "batch-history")
    row = page.locator("main tbody tr").filter(has_text="Out").first
    row.locator("a[href*='/events/']").click()
    shoot(page, width, "event-page")
    page.get_by_role("link", name="Correct").click()
    page.locator("main [name=qty]").fill("3")
    page.locator("main [name=reason_code]").select_option("correction_wrong_quantity")
    shoot(page, width, "correct-form")
    page.get_by_role("button", name="Check").click()
    page.get_by_text("It will hold").wait_for()
    shoot(page, width, "correct-checked")
    page.go_back()
    page.get_by_role("link", name="Void").click()
    page.locator("main [name=reason_code]").select_option("void_wrong_batch")
    page.get_by_role("button", name="Check").click()
    page.get_by_text("It will hold").wait_for()
    shoot(page, width, "void-checked")
    page.goto(f"{site_url}/batches/{batch}/count/")
    shoot(page, width, "count-done-by")
