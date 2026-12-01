"""U3.4b G5: pictures of the comments and results pages at 375 px and 1280 px,
local only.

Not collected by the normal run (the name is not `test_*`). Run it by hand:

    SHOTS_FOLDER=docs/roadmap/units/u3.4b-g5-screenshots \\
        UV_ENV_FILE=.env uv run pytest e2e/shots_u3_4b.py --no-cov -p no:cacheprovider
"""

import uuid

import pytest
from django.contrib.auth.models import User
from playwright.sync_api import Page

from cucumber.accounts.permissions import Role
from cucumber.batches.services import start_batch
from cucumber.batches.tests.conftest import a_start
from cucumber.core.tests.rows import make_plant
from cucumber.core.tests.stock import log, make_staff
from cucumber.media.comments import post_comment
from cucumber.media.tests.support import (
    OTHER_RECIPE,
    dated_version,
    days_back,
    restore_media_rows,
    save_next,
)
from e2e.pages import fits_the_phone, sign_in_as, small_targets
from e2e.shots_u3_4a import SIZES, shoot

pytestmark = pytest.mark.django_db(transaction=True)

CODE = "M003"
BATCHES = 5  # the fewest that give a figure
COMMENTS = 25  # more than the medium page shows, so "Show all" appears


def load(tech: User) -> None:
    """Version 1 from 5 days ago, version 2 from today, five batches on it (one
    part contaminated) and enough comments for a second look."""
    dated_version(tech.pk, 1, days_back(5))
    save_next(tech, OTHER_RECIPE, based_on=1, reason="More BA")
    plant = make_plant(tech.pk)
    for number in range(BATCHES):
        started = start_batch(uuid.uuid4(), tech, plant, a_start(media_code=CODE))
        if number == 0:
            log(
                tech,
                started.batch_ids[0],
                "contamination",
                qty_out=3,
                reason_code="contamination_fungal",
            )


@pytest.mark.parametrize("width", list(SIZES))
def test_shots(width: str, page: Page, site_url: str, account: tuple[str, str]) -> None:
    restore_media_rows()
    sign_in_as(Role.TECH, page, site_url, account)
    tech = make_staff("tech_other", "tech")
    load(tech)
    # The posting limit is per person: three people, under 10 each.
    posters = [make_staff(f"poster_{n}", "tech") for n in range(3)]
    for number in range(COMMENTS):
        post_comment(
            posters[number % 3],
            CODE,
            f"Browning at week 3 in the P1 jars, shelf {number}.\nWatch the next pour.",
        )
    page.set_viewport_size({"width": SIZES[width][0], "height": SIZES[width][1]})
    results = f"{site_url}/media/{CODE}/results/"
    for name, url in (
        ("medium", f"{site_url}/media/{CODE}/"),
        ("edit-form", f"{site_url}/media/{CODE}/edit/"),
        ("comments", f"{site_url}/media/{CODE}/comments/"),
        ("results", results),
        ("batch-list", f"{results}batches/?v=2&unit=vessel"),
    ):
        response = page.goto(url)
        assert response is not None and response.ok, url
        shoot(page, width, name)
        if width == "375":
            fits_the_phone(page)
            assert small_targets(page) == [], url
