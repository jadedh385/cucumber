"""U5.3 G5: pictures of the Dashboard at 375 px and 1280 px, local only.

Not collected by the normal run (the name is not `test_*`). Run it by hand:

    SHOTS_FOLDER=docs/roadmap/units/u5.3-g5-screenshots \\
        UV_ENV_FILE=.env uv run pytest e2e/shots_u5_3.py --no-cov -p no:cacheprovider
"""

import pytest
from django.contrib.auth.models import User
from playwright.sync_api import Page

from cucumber.accounts.permissions import Role
from cucumber.batches.tests.growth_measured import jars
from cucumber.core.tests.rows import make_plant
from cucumber.core.tests.stock import make_staff, restore_reference_rows
from cucumber.media.tests.support import restore_media_rows
from e2e.pages import fits_the_phone, sign_in_as, small_targets
from e2e.shots_u3_4a import SIZES, shoot
from e2e.shots_u5_1b import load

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.mark.parametrize("width", list(SIZES))
def test_shots(width: str, page: Page, site_url: str, account: tuple[str, str]) -> None:
    restore_reference_rows()
    restore_media_rows()
    sign_in_as(Role.SUPERVISOR, page, site_url, account)
    page.set_viewport_size({"width": SIZES[width][0], "height": SIZES[width][1]})
    problems: list[str] = []

    def take(name: str, url: str) -> None:
        response = page.goto(url)
        assert response is not None and response.ok, url
        shoot(page, width, name)
        if width == "375":
            fits_the_phone(page)
            problems.extend(f"{name}: {each}" for each in small_targets(page))

    home = f"{site_url}/metrics/"
    take("empty", home)
    load(make_staff("tech_other", "tech"))
    take("dashboard", home)
    now = page.locator("#chart-now a[href^='/metrics/now/']").first
    take("now-list", f"{site_url}{now.get_attribute('href')}")
    page.goto(home)
    bar = page.locator("main a[href*='back=dashboard']").first
    take("bar-list", f"{site_url}{bar.get_attribute('href')}")
    # The signed-in person has no batches yet: "You: none".
    take("just-me-none", f"{home}?me=on")
    me = User.objects.get(username__startswith="e2e-supervisor")
    mine = make_plant(me.pk, full_name="Gloriosum")
    for _ in range(5):  # the fewest batches a figure is drawn from
        jars(me, mine, days=40)
    take("just-me", f"{home}?me=on")
    page.goto(home)
    plant = page.locator("main select[name=plant] option").nth(1)
    take("one-plant", f"{home}?plant={plant.get_attribute('value')}")
    take("bad-dates", f"{home}?from=2026-12-04&to=2026-12-01")
    assert problems == []
