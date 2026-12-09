"""U3.4a G5: pictures of the Media pages at 375 px and 1280 px, local only.

Not collected by the normal run (the name is not `test_*`). Run it by hand:

    SHOTS_FOLDER=docs/roadmap/units/u3.4a-g5-screenshots \\
        UV_ENV_FILE=.env uv run pytest e2e/shots_u3_4a.py --no-cov -p no:cacheprovider
"""

import os
from pathlib import Path

import pytest
from playwright.sync_api import Page, expect

from cucumber.accounts.permissions import Role
from cucumber.media.tests.support import restore_media_rows
from e2e.pages import sign_in_as

pytestmark = pytest.mark.django_db(transaction=True)

SIZES = {"375": (375, 812), "1280": (1280, 800)}
FOLDER = Path(os.environ.get("SHOTS_FOLDER", "shots-u3.4a"))


def shoot(page: Page, width: str, name: str) -> None:
    FOLDER.mkdir(parents=True, exist_ok=True)
    page.wait_for_load_state("networkidle")
    page.screenshot(
        path=str(FOLDER / f"{name}-{width}.png"), full_page=True, caret="initial"
    )


def field(name: str) -> str:
    return f"main [name={name}]"


def press(page: Page, value: str) -> None:
    page.locator(f"main button[name=button][value={value}]").click()


@pytest.mark.parametrize("width", list(SIZES))
def test_shots(width: str, page: Page, site_url: str, account: tuple[str, str]) -> None:
    restore_media_rows()
    sign_in_as(Role.TECH, page, site_url, account)
    page.set_viewport_size({"width": SIZES[width][0], "height": SIZES[width][1]})

    page.goto(f"{site_url}/")
    shoot(page, width, "home")
    page.goto(f"{site_url}/media/")
    shoot(page, width, "overview")
    page.goto(f"{site_url}/media/new/")
    shoot(page, width, "new-medium")
    page.goto(f"{site_url}/media/M003/")
    shoot(page, width, "medium-empty")

    page.goto(f"{site_url}/media/M003/edit/")
    page.locator(field("base_medium")).fill("MS")
    page.locator(field("target_ph")).fill("5.8")
    page.locator(field("note")).fill("Autoclave 20 minutes.\nAdd BA before.")
    page.locator(field("row_0_component")).select_option(label="BA")
    page.locator(field("row_0_amount")).fill("0.5")
    page.locator(field("row_0_unit")).select_option(label="mg/L")
    page.locator(field("row_1_component")).select_option(label="Sugar")
    shoot(page, width, "edit-form")
    page.locator(field("reason")).fill("First recipe")
    press(page, "save")  # row 2 is unfinished
    expect(page.get_by_text("Row 2").first).to_be_visible()
    shoot(page, width, "edit-row-error")
    page.locator(field("row_1_amount")).fill("30")
    page.locator(field("row_1_unit")).select_option(label="g/L")
    press(page, "save")
    expect(page.get_by_text("version 1").first).to_be_visible()

    page.goto(f"{site_url}/media/M003/edit/")
    page.locator(field("row_0_amount")).fill("1")
    page.locator(field("reason")).fill("More BA")
    press(page, "save")
    expect(page.get_by_text("version 2").first).to_be_visible()
    shoot(page, width, "medium-two-versions")
    page.goto(f"{site_url}/media/M003/v/1/")
    shoot(page, width, "old-version")
    page.goto(f"{site_url}/media/M003/compare/?a=1&b=2")
    shoot(page, width, "compare")
