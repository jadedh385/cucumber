"""U1.11 G5: pictures of the container page at 375 px and 1280 px, local only.

Not collected by the normal run (the name is not `test_*`). Run it by hand:

    SHOTS_FOLDER=docs/roadmap/units/u1.11-g5-screenshots \\
        UV_ENV_FILE=.env uv run pytest e2e/shots_u1_11.py --no-cov -p no:cacheprovider
"""

import re

import pytest
from playwright.sync_api import Page, expect

from cucumber.accounts.permissions import Role
from cucumber.batches.tests.conftest import started
from cucumber.core.tests.rows import make_plant
from cucumber.core.tests.stock import make_staff, restore_reference_rows
from e2e.pages import fits_the_phone, sign_in_as, small_targets, tap
from e2e.shots_u3_4a import SIZES, shoot
from e2e.test_batches import field

pytestmark = pytest.mark.django_db(transaction=True)

LONG_REASON = "Picked the wrong size " + "x" * 80  # the wrap case from G4


@pytest.mark.parametrize("width", list(SIZES))
def test_shots(width: str, page: Page, site_url: str, account: tuple[str, str]) -> None:
    restore_reference_rows()
    sign_in_as(Role.SUPERVISOR, page, site_url, account)
    tech = make_staff("tech_other", "tech")
    batch = started(tech, make_plant(tech.pk))
    page.set_viewport_size({"width": SIZES[width][0], "height": SIZES[width][1]})
    page.goto(f"{site_url}/batches/{batch}/")
    shoot(page, width, "batch-before")
    tap(page, page.get_by_role("link", name="Change container"))
    shoot(page, width, "form")
    page.locator(field("container_type")).select_option("jar")
    page.locator(field("plants_per_vessel")).fill("6")
    page.locator(field("note")).fill(LONG_REASON)
    tap(page, page.get_by_role("button", name="Check"))
    shoot(page, width, "check")
    tap(page, page.get_by_role("button", name="Save"))
    expect(page.get_by_text(re.compile(r"B001 is now in Jar\."))).to_be_visible()
    shoot(page, width, "batch-after")
    if width == "375":
        fits_the_phone(page)
        assert small_targets(page) == []
