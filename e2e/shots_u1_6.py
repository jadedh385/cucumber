"""U1.6 G5: pictures of the Stage change and Transfer pages (form, check step,
saved page) at 375 px and 1280 px, local only.

Not collected by the normal run (the name is not `test_*`). Run it by hand:

    SHOTS_FOLDER=docs/roadmap/units/u1.6-g5-screenshots \\
        .venv/bin/pytest e2e/shots_u1_6.py --no-cov -p no:cacheprovider
"""

import os
import re
import uuid
from pathlib import Path

import pytest
from playwright.sync_api import Page, expect

from cucumber.accounts.permissions import Role
from cucumber.batches.services import start_batch
from cucumber.batches.tests.conftest import a_start
from cucumber.core.tests.rows import make_plant
from cucumber.core.tests.stock import make_staff, restore_reference_rows
from e2e.pages import sign_in_as

pytestmark = pytest.mark.django_db(transaction=True)

SIZES = {"375": (375, 812), "1280": (1280, 800)}
FOLDER = Path(os.environ.get("SHOTS_FOLDER", "shots-u1.6"))


def shoot(page: Page, width: str, name: str) -> None:
    FOLDER.mkdir(parents=True, exist_ok=True)
    page.wait_for_load_state("networkidle")
    page.screenshot(path=str(FOLDER / f"{name}-{width}.png"), full_page=True)


def field(name: str) -> str:
    return f"main [name={name}]"


@pytest.mark.parametrize("width", list(SIZES))
def test_shots(width: str, page: Page, site_url: str, account: tuple[str, str]) -> None:
    restore_reference_rows()
    sign_in_as(Role.TECH, page, site_url, account)
    page.set_viewport_size({"width": SIZES[width][0], "height": SIZES[width][1]})
    starter = make_staff(f"shots_{width}", "tech")
    plant = make_plant(starter.pk)
    [batch] = start_batch(uuid.uuid4(), starter, plant, a_start()).batch_ids

    page.goto(f"{site_url}/batches/{batch}/")
    shoot(page, width, "batch-page")

    page.goto(f"{site_url}/batches/{batch}/stage/")
    page.locator(field("stage")).select_option("P4")
    shoot(page, width, "stage-form")
    page.get_by_role("button", name="Check").click()
    expect(page.get_by_text(re.compile(r"P2 → P4"))).to_be_visible()
    shoot(page, width, "stage-checked")
    page.get_by_role("button", name="Save").click()
    expect(page.get_by_text(re.compile(r"Stage changed:"))).to_be_visible()
    shoot(page, width, "stage-saved")

    page.goto(f"{site_url}/batches/{batch}/transfer/")
    page.locator(field("qty")).fill("10")
    page.locator(field("stage")).select_option("A1")
    shoot(page, width, "transfer-form")
    page.get_by_role("button", name="Check").click()
    expect(page.get_by_text(re.compile(r"will hold"))).to_be_visible()
    shoot(page, width, "transfer-checked")
    page.get_by_role("button", name="Save").click()
    expect(page.get_by_text(re.compile(r"Transfer saved\."))).to_be_visible()
    shoot(page, width, "transfer-saved")
