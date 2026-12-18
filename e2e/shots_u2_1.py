"""U2.1 G5: pictures of the line page, the batch page's link and the plant
page's Lines table at 375 px and 1280 px, local only.

Not collected by the normal run (the name is not `test_*`). Run it by hand:

    SHOTS_FOLDER=docs/roadmap/units/u2.1-g5-screenshots \\
        UV_ENV_FILE=.env uv run pytest e2e/shots_u2_1.py --no-cov -p no:cacheprovider
"""

import pytest
from playwright.sync_api import Page

from cucumber.accounts.permissions import Role
from cucumber.batches.tests.line_stock import built_line, contaminate
from cucumber.core.tests.rows import make_plant
from cucumber.core.tests.stock import make_staff, restore_reference_rows
from e2e.pages import fits_the_phone, sign_in_as, small_targets
from e2e.shots_u3_4a import SIZES, shoot

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.mark.parametrize("width", list(SIZES))
def test_shots(width: str, page: Page, site_url: str, account: tuple[str, str]) -> None:
    restore_reference_rows()
    sign_in_as(Role.SUPERVISOR, page, site_url, account)
    tech = make_staff("tech_other", "tech")
    plant = make_plant(tech.pk, full_name="Gloriosum")
    stock = built_line(tech, plant)
    contaminate(tech, stock.top, 3, note="white fuzz")
    page.set_viewport_size({"width": SIZES[width][0], "height": SIZES[width][1]})
    for name, url in (
        ("line", f"{site_url}/batches/{stock.top}/line/"),
        ("batch-with-link", f"{site_url}/batches/{stock.first_child}/"),
        ("plant-lines", f"{site_url}/plants/{plant}/"),
    ):
        response = page.goto(url)
        assert response is not None and response.ok, url
        shoot(page, width, name)
        if width == "375":
            fits_the_phone(page)
            assert small_targets(page) == [], url
