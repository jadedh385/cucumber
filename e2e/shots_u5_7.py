"""U5.7 G5: pictures of the reservation pages at 375 px and 1280 px, local only.

Not collected by the normal run (the name is not `test_*`). Run it by hand:

    SHOTS_FOLDER=docs/roadmap/units/u5.7-g5-screenshots \\
        UV_ENV_FILE=.env uv run pytest e2e/shots_u5_7.py --no-cov -p no:cacheprovider
"""

import pytest
from playwright.sync_api import Page

from cucumber.accounts.permissions import Role
from cucumber.batches.tests.available_stock import plants_at, portfolio
from cucumber.core.tests.stock import make_staff, restore_reference_rows
from cucumber.reservations.tests.support import reserved, switch
from e2e.pages import fits_the_phone, sign_in_as, small_targets
from e2e.shots_u3_4a import SIZES, field, shoot

pytestmark = pytest.mark.django_db(transaction=True)


def check(page: Page, width: str, name: str) -> None:
    shoot(page, width, name)
    if width == "375":
        fits_the_phone(page)
        assert small_targets(page) == [], name


@pytest.mark.parametrize("width", list(SIZES))
def test_shots(width: str, page: Page, site_url: str, account: tuple[str, str]) -> None:
    restore_reference_rows()
    switch(on=True)
    sign_in_as(Role.SUPERVISOR, page, site_url, account)
    tech = make_staff("tech_other", "tech")
    boss = make_staff("boss", "supervisor")
    plant = portfolio(tech.pk)
    batch = plants_at(tech, plant, 12)
    first = reserved(boss, plant, 8, order="SO-1001")
    reserved(boss, plant, 7, order="SO-1002")  # short by 3
    page.set_viewport_size({"width": SIZES[width][0], "height": SIZES[width][1]})

    for name, url in (
        ("plants-list", "/plants/"),
        ("plant-page", f"/plants/{plant}/"),
        ("reservations", "/reservations/"),
        ("release-form", f"/reservations/{first}/release/"),
        ("sale-form", f"/batches/{batch}/sale/"),
    ):
        response = page.goto(f"{site_url}{url}")
        assert response is not None and response.ok, url
        check(page, width, name)

    page.goto(f"{site_url}/plants/{plant}/reserve/")
    check(page, width, "reserve-form")
    page.locator(field("sale_channel")).select_option("shopify")
    page.locator(field("order_id")).fill("SO-1003")
    page.locator(field("qty")).fill("5")
    page.get_by_role("button", name="Check").click()
    page.get_by_text("Only 0 free").wait_for()
    check(page, width, "reserve-check-short")
