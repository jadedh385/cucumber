"""U5.8b G5: pictures of the cross-unit Transfer and Subculture pages at 375 px
and 1280 px, local only.

Not collected by the normal run (the name is not `test_*`). Run it by hand:

    SHOTS_FOLDER=docs/roadmap/units/u5.8b-g5-screenshots \\
        UV_ENV_FILE=.env uv run pytest e2e/shots_u5_8b.py --no-cov -p no:cacheprovider
"""

import pytest
from playwright.sync_api import Page

from cucumber.accounts.permissions import Role
from cucumber.batches.tests.conftest import started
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
    jars = started(tech, plant, qty=24)  # 24 vessels, 5 a vessel, Lab at P2
    pots = started(  # 25 plants in 4-inch pots, Nursery at A1
        tech,
        plant,
        qty=25,
        location_code="nursery",
        stage_code="A1",
        count_unit="plant",
        container_type_code="pot_4in",
        plants_per_vessel=None,
    )
    page.set_viewport_size({"width": SIZES[width][0], "height": SIZES[width][1]})
    for name, url in (
        ("transfer-from-vessels", f"{site_url}/batches/{jars}/transfer/"),
        ("transfer-from-plants", f"{site_url}/batches/{pots}/transfer/"),
        ("subculture-vessels", f"{site_url}/batches/{jars}/subculture/"),
        ("subculture-plants", f"{site_url}/batches/{pots}/subculture/"),
        ("dashboard", f"{site_url}/metrics/"),
    ):
        response = page.goto(url)
        assert response is not None and response.ok, url
        shoot(page, width, name)
        if width == "375":
            fits_the_phone(page)
            assert small_targets(page) == [], url
