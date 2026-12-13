"""U5.8a G5: pictures of the "about" plants figure at 375 px and 1280 px, local only.

Not collected by the normal run (the name is not `test_*`). Run it by hand:

    SHOTS_FOLDER=docs/roadmap/units/u5.8a-g5-screenshots \\
        UV_ENV_FILE=.env uv run pytest e2e/shots_u5_8a.py --no-cov -p no:cacheprovider
"""

import pytest
from playwright.sync_api import Page

from cucumber.accounts.permissions import Role
from cucumber.batches.tests.conftest import started, started_unnumbered
from cucumber.core.tests.rows import make_plant
from cucumber.core.tests.stock import make_staff, restore_reference_rows
from cucumber.media.tests.support import restore_media_rows
from e2e.pages import fits_the_phone, sign_in_as, small_targets
from e2e.shots_u3_4a import SIZES, shoot

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.mark.parametrize("width", list(SIZES))
def test_shots(width: str, page: Page, site_url: str, account: tuple[str, str]) -> None:
    restore_reference_rows()
    restore_media_rows()
    sign_in_as(Role.SUPERVISOR, page, site_url, account)
    tech = make_staff("tech_other", "tech")
    plant = make_plant(tech.pk, full_name="Gloriosum")
    numbered = started(tech, plant)  # 12 vessels x 5: "about 60 plants"
    started_unnumbered(tech, plant)  # 12 vessels, one plant each
    started(tech, plant, count_unit="plant", plants_per_vessel=None)
    page.set_viewport_size({"width": SIZES[width][0], "height": SIZES[width][1]})
    for name, url in (
        ("batch", f"{site_url}/batches/{numbered}/"),
        ("dashboard", f"{site_url}/metrics/"),
        ("plant", f"{site_url}/plants/{plant}/"),
        ("results", f"{site_url}/media/M001/results/"),
    ):
        response = page.goto(url)
        assert response is not None and response.ok, url
        shoot(page, width, name)
        if width == "375":
            fits_the_phone(page)
            assert small_targets(page) == [], url
