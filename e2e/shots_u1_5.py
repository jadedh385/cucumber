"""U1.5 G5: pictures of the Subculture form, its check step and saved page, a
quarantined batch with its children, and the Release check step, at 375 px and
1280 px, local only.

Not collected by the normal run (the name is not `test_*`). Run it by hand:

    SHOTS_FOLDER=docs/roadmap/units/u1.5-g5-screenshots \\
        .venv/bin/pytest e2e/shots_u1_5.py --no-cov -p no:cacheprovider
"""

import os
import re
import uuid
from pathlib import Path

import pytest
from playwright.sync_api import Page, expect

from cucumber.accounts.permissions import Role
from cucumber.batches.models import Batch
from cucumber.batches.services import start_batch
from cucumber.batches.tests.conftest import a_start
from cucumber.core.tests.rows import make_plant
from cucumber.core.tests.stock import make_staff, restore_reference_rows
from e2e.pages import sign_in_as

pytestmark = pytest.mark.django_db(transaction=True)

SIZES = {"375": (375, 812), "1280": (1280, 800)}
FOLDER = Path(os.environ.get("SHOTS_FOLDER", "shots-u1.5"))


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
    [batch] = start_batch(
        uuid.uuid4(), starter, make_plant(starter.pk), a_start()
    ).batch_ids

    page.goto(f"{site_url}/batches/{batch}/")
    shoot(page, width, "batch-page")
    page.get_by_role("link", name="Subculture").click()
    page.locator(field("taken")).fill("6")
    page.locator(field("children")).fill("5")
    page.locator(field("per_child")).fill("3")
    page.locator(f"{field('count_unit')}[value=plant]").check()
    page.locator(field("container_type")).select_option("jar")
    page.locator(field("media_code")).select_option("M001")
    page.locator(field("stage")).select_option("P1")
    page.locator(field("kept")).fill("1")
    shoot(page, width, "subculture-form")
    page.get_by_role("button", name="Check").click()
    expect(page.get_by_text(re.compile(r"6 vessels taken"))).to_be_visible()
    shoot(page, width, "subculture-checked")
    page.get_by_role("button", name="Save").click()
    expect(page.get_by_text(re.compile(r"Subculture saved\."))).to_be_visible()
    shoot(page, width, "subculture-saved")

    held = Batch.objects.get(parent_batch_id=batch, origin="quarantine")
    page.goto(f"{site_url}/batches/{held.pk}/")
    shoot(page, width, "quarantined-batch")
    page.get_by_role("link", name="Release").click()
    page.get_by_role("button", name="Check").click()
    expect(page.get_by_text(re.compile(r"Its count stays"))).to_be_visible()
    shoot(page, width, "release-checked")
