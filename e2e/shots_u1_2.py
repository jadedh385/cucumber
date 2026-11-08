"""U1.2 G5: pictures of every status-move page at 375 px and 1280 px, local only.

Not collected by the normal run (the name is not `test_*`). Run it by hand:

    SHOTS_FOLDER=docs/roadmap/units/u1.2-g5-screenshots \\
        uv run pytest e2e/shots_u1_2.py --no-cov -p no:cacheprovider

It uses the local live server and a throwaway test database, as the E2E suite
does. It changes nothing on staging.
"""

import os
from pathlib import Path

import pytest
from playwright.sync_api import Page, expect

from cucumber.accounts.permissions import Role
from cucumber.core.tests.stock import make_staff, restore_reference_rows
from cucumber.plants.tests.conftest import plant_in
from e2e.pages import sign_in_as

pytestmark = pytest.mark.django_db(transaction=True)

SIZES = {"375": (375, 812), "1280": (1280, 800)}
FOLDER = Path(os.environ.get("SHOTS_FOLDER", "shots-u1.2"))


def shoot(page: Page, width: str, name: str) -> None:
    FOLDER.mkdir(parents=True, exist_ok=True)
    page.wait_for_load_state("networkidle")
    page.screenshot(path=str(FOLDER / f"{name}-{width}.png"), full_page=True)


def fill_reason(page: Page) -> None:
    reason = page.get_by_label("Reason")
    if reason.count():
        reason.select_option(index=1)
    page.get_by_label("Note").fill("Picture for the G5 note")


@pytest.mark.parametrize("width", list(SIZES))
def test_shots(width: str, page: Page, site_url: str, account: tuple[str, str]) -> None:
    restore_reference_rows()
    sign_in_as(Role.ADMIN, page, site_url, account)
    page.set_viewport_size({"width": SIZES[width][0], "height": SIZES[width][1]})
    maker = make_staff(f"shots_{width}", "tech").pk
    suffix = f"{width[0]}"
    collection = plant_in("collection", maker, full_name=f"Collection plant {suffix}")
    portfolio = plant_in(
        "portfolio", maker, f"PHL00{suffix}", full_name=f"Portfolio plant {suffix}"
    )
    retired = plant_in("retired", maker, full_name=f"Retired plant {suffix}")

    for name, plant, move in (
        ("promote", collection, "promote"),
        ("void-collection", collection, "void"),
        ("demote", portfolio, "demote"),
        ("void-portfolio", portfolio, "void"),
        ("retire", portfolio, "retire"),
        ("bring-back", retired, "bring-back"),
    ):
        page.goto(f"{site_url}/plants/{plant}/{move}/")
        shoot(page, width, name)
    page.goto(f"{site_url}/plants/{portfolio}/")
    shoot(page, width, "plant-page")

    # Two tabs: the second Retires the plant, then the first (still showing
    # Demote on a Portfolio plant) confirms.
    stale = page.context.new_page()
    stale.set_viewport_size({"width": SIZES[width][0], "height": SIZES[width][1]})
    stale.goto(f"{site_url}/plants/{portfolio}/demote/")
    page.goto(f"{site_url}/plants/{portfolio}/retire/")
    fill_reason(page)
    page.get_by_role("button", name="Confirm").click()
    expect(page.get_by_text("retired")).to_be_visible()
    fill_reason(stale)
    stale.get_by_role("button", name="Confirm").click()
    shoot(stale, width, "stale-tab")
