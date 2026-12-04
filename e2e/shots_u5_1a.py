"""U5.1a G5: pictures of the Metrics pages at 375 px and 1280 px, local only.

Not collected by the normal run (the name is not `test_*`). Run it by hand:

    SHOTS_FOLDER=docs/roadmap/units/u5.1a-g5-screenshots \\
        UV_ENV_FILE=.env uv run pytest e2e/shots_u5_1a.py --no-cov -p no:cacheprovider
"""

import pytest
from django.contrib.auth.models import User
from playwright.sync_api import Page

from cucumber.accounts.permissions import Role
from cucumber.batches.tests.conftest import started
from cucumber.batches.tests.measured import contaminate, five_batches, five_used_55_made
from cucumber.core.tests.rows import make_plant
from cucumber.core.tests.stock import make_staff, restore_reference_rows
from cucumber.media.tests.support import restore_media_rows
from e2e.pages import fits_the_phone, sign_in_as, small_targets
from e2e.shots_u3_4a import SIZES, shoot

pytestmark = pytest.mark.django_db(transaction=True)


def load(tech: User) -> None:
    """Five vessel batches (some contaminated), two plant batches (under the
    minimum) and one subculture session, so every table has a line."""
    plant = make_plant(tech.pk)
    batches = five_batches(tech, plant)
    contaminate(tech, batches[0], 3)
    contaminate(tech, batches[1], 2)
    for _ in range(2):
        started(
            tech, plant, count_unit="plant", plants_per_vessel=None, media_code="M003"
        )
    parent = started(tech, plant, qty=20)
    five_used_55_made(tech, parent)


@pytest.mark.parametrize("width", list(SIZES))
def test_shots(width: str, page: Page, site_url: str, account: tuple[str, str]) -> None:
    restore_reference_rows()
    restore_media_rows()
    sign_in_as(Role.SUPERVISOR, page, site_url, account)
    load(make_staff("tech_other", "tech"))
    page.set_viewport_size({"width": SIZES[width][0], "height": SIZES[width][1]})

    def take(name: str, url: str) -> None:
        response = page.goto(url)
        assert response is not None and response.ok, url
        shoot(page, width, name)
        if width == "375":
            fits_the_phone(page)
            assert small_targets(page) == [], url

    take("home", f"{site_url}/")
    for by in ("plant", "medium", "week", "staff", "output"):
        take(f"by-{by}", f"{site_url}/metrics/?by={by}")
    page.goto(f"{site_url}/metrics/?by=medium")
    behind = page.locator("main table a").first.get_attribute("href")
    take("batch-list", f"{site_url}{behind}")
    take("bad-dates", f"{site_url}/metrics/?by=week&from=2026-12-04&to=2026-12-01")
    take("empty", f"{site_url}/metrics/?by=week&from=2001-01-01&to=2001-01-02")
