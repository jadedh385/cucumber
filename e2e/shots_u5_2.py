"""U5.2 G5: pictures of availability at 375 px and 1280 px, local only.

Not collected by the normal run (the name is not `test_*`). Run it by hand:

    SHOTS_FOLDER=docs/roadmap/units/u5.2-g5-screenshots \\
        UV_ENV_FILE=.env uv run pytest e2e/shots_u5_2.py --no-cov -p no:cacheprovider
"""

import pytest
from playwright.sync_api import Page

from cucumber.accounts.permissions import Role
from cucumber.batches.tests.available_stock import plants_at, portfolio
from cucumber.core.tests.stock import make_staff, restore_reference_rows
from cucumber.plants.tests.conftest import plant_in
from e2e.pages import fits_the_phone, sign_in_as, small_targets
from e2e.shots_u3_4a import SIZES, shoot

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.mark.parametrize("width", list(SIZES))
def test_shots(width: str, page: Page, site_url: str, account: tuple[str, str]) -> None:
    restore_reference_rows()
    tech = make_staff("tech_other", "tech")
    # One plant for each answer the page can give (AC10).
    yes = portfolio(tech.pk, full_name="Birkin")
    plants_at(tech, yes, 12)
    plants_at(tech, yes, 3, location="lab")
    below = portfolio(tech.pk, sku="PHL005", minimum=10, full_name="Gloriosum")
    plants_at(tech, below, 6)
    no_stock = portfolio(tech.pk, sku="PHL006", full_name="Melanochrysum")
    collection = plant_in("collection", tech.pk, full_name="Verrucosum")
    plants_at(tech, collection, 4)
    sign_in_as(Role.READ_ONLY, page, site_url, account)
    page.set_viewport_size({"width": SIZES[width][0], "height": SIZES[width][1]})
    problems: list[str] = []
    pages = {
        "list": "/plants/",
        "yes": f"/plants/{yes}/",
        "below-minimum": f"/plants/{below}/",
        "no-stock": f"/plants/{no_stock}/",
        "not-portfolio": f"/plants/{collection}/",
    }
    for name, path in pages.items():
        response = page.goto(f"{site_url}{path}")
        assert response is not None and response.ok, path
        shoot(page, width, name)
        if width == "375":
            fits_the_phone(page)
            problems.extend(f"{name}: {each}" for each in small_targets(page))
    assert problems == []
