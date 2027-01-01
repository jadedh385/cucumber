"""U5.11 G5: pictures of the cuttings screens at 375 px and 1280 px, local only.

Not collected by the normal run (the name is not `test_*`). Run it by hand:

    SHOTS_FOLDER=docs/roadmap/units/u5.11-g5-screenshots \\
        UV_ENV_FILE=.env uv run pytest e2e/shots_u5_11.py --no-cov -p no:cacheprovider
"""

import re
import uuid

import pytest
from playwright.sync_api import Page, expect

from cucumber.accounts.permissions import Role
from cucumber.batches.models import Batch
from cucumber.batches.services import start_batch
from cucumber.batches.tests.conftest import a_start
from cucumber.core.tests.rows import make_plant
from cucumber.core.tests.stock import make_staff, restore_reference_rows
from cucumber.events.models import Event
from e2e.pages import sign_in_as
from e2e.shots_u3_4a import SIZES, field
from e2e.shots_u5_7 import check

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.mark.parametrize("width", list(SIZES))
def test_shots(width: str, page: Page, site_url: str, account: tuple[str, str]) -> None:
    restore_reference_rows()
    sign_in_as(Role.SUPERVISOR, page, site_url, account)
    starter = make_staff("tech_other", "tech")
    [batch] = start_batch(
        uuid.uuid4(), starter, make_plant(starter.pk), a_start()
    ).batch_ids
    page.set_viewport_size({"width": SIZES[width][0], "height": SIZES[width][1]})

    page.goto(f"{site_url}/batches/{batch}/subculture/")
    check(page, width, "subculture-form")
    page.locator(field("taken")).fill("0")
    page.locator(field("children")).fill("3")
    page.locator(field("per_child")).fill("10")
    page.locator(f"{field('count_unit')}[value=plant]").check()
    page.locator(field("container_type")).select_option("jar")
    page.locator(field("media_code")).select_option("M001")
    page.locator(field("stage")).select_option("P1")
    page.get_by_role("button", name="Check").click()
    expect(page.get_by_text(re.compile(r"keeps its 12 vessels"))).to_be_visible()
    check(page, width, "check-step")
    page.get_by_role("button", name="Save").click()
    expect(page.get_by_text(re.compile(r"holds 12 vessels"))).to_be_visible()
    check(page, width, "saved")

    cut = Event.objects.get(batch_id=batch, action="subculture")
    child = Batch.objects.filter(parent_batch_id=batch).order_by("id")[0]
    for name, url in (
        ("parent", f"/batches/{batch}/"),
        ("child", f"/batches/{child.pk}/"),
        ("correct-page", f"/events/{cut.pk}/correct/"),
        ("void-page", f"/events/{cut.pk}/void/"),
        ("multiplication", "/metrics/?by=factor"),
    ):
        response = page.goto(f"{site_url}{url}")
        assert response is not None and response.ok, url
        check(page, width, name)
