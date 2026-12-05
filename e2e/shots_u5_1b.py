"""U5.1b G5: pictures of the growth tables at 375 px and 1280 px, local only.

Not collected by the normal run (the name is not `test_*`). Run it by hand:

    SHOTS_FOLDER=docs/roadmap/units/u5.1b-g5-screenshots \\
        UV_ENV_FILE=.env uv run pytest e2e/shots_u5_1b.py --no-cov -p no:cacheprovider
"""

import pytest
from django.contrib.auth.models import User
from playwright.sync_api import Page

from cucumber.accounts.permissions import Role
from cucumber.batches.tests.growth_measured import jars, moved, subcultured
from cucumber.core.tests.rows import make_plant
from cucumber.core.tests.stock import make_staff, restore_reference_rows
from cucumber.media.tests.support import restore_media_rows
from e2e.pages import (
    SMALLEST_TARGET,
    fits_the_phone,
    sign_in_as,
    small_targets,
)
from e2e.shots_u3_4a import SIZES, shoot

pytestmark = pytest.mark.django_db(transaction=True)


def load(tech: User) -> None:
    """One plant with five families that reached `P4` (every figure shows), and
    one with a single running line (every figure is under its minimum)."""
    full = make_plant(tech.pk)
    for number in range(5):
        parent = jars(tech, full, days=40)
        [child] = subcultured(
            tech, parent, used=2, children=1, per_child=11 + number,
            days=19 - number, stage_code="P2",
        )  # fmt: skip
        moved(tech, child, "P4", days=2)
    few = make_plant(tech.pk, full_name="Birkin")
    subcultured(tech, jars(tech, few, days=12), days=3)


@pytest.mark.parametrize("width", list(SIZES))
def test_shots(width: str, page: Page, site_url: str, account: tuple[str, str]) -> None:
    restore_reference_rows()
    restore_media_rows()
    sign_in_as(Role.SUPERVISOR, page, site_url, account)
    load(make_staff("tech_other", "tech"))
    page.set_viewport_size({"width": SIZES[width][0], "height": SIZES[width][1]})
    problems: list[str] = []

    def take(name: str, url: str) -> None:
        response = page.goto(url)
        assert response is not None and response.ok, url
        shoot(page, width, name)
        if width == "375":
            fits_the_phone(page)
            if name == "saleable-list":  # two links a card: measure the second
                for link in page.locator("main tbody td:not(.kit-main) a").all():
                    box = link.bounding_box()
                    assert box is not None and box["height"] >= SMALLEST_TARGET
            else:
                problems.extend(f"{name}: {each}" for each in small_targets(page))

    for by in ("factor", "stage", "saleable"):
        table = f"{site_url}/metrics/?by={by}"
        take(by, table)
        page.locator("main summary").click()
        shoot(page, width, f"{by}-how-counted")
        behind = page.locator("main table a").first.get_attribute("href")
        take(f"{by}-list", f"{site_url}{behind}")
    take("medium-results", f"{site_url}/media/M003/results/")
    take("bad-dates", f"{site_url}/metrics/?by=factor&from=2026-12-04&to=2026-12-01")
    take("empty", f"{site_url}/metrics/?by=stage&from=2001-01-01&to=2001-01-02")
    assert problems == []
