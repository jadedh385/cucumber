"""U5.8b F2, design §5.2, §10: vessels become plants one-handed, 375 × 812.

A Tech deflasks part of a Lab batch of 12 vessels, about 5 plants each, into
a new Nursery batch counting plants. Typing **How many** fills **Plants in**
with vessels × plants per vessel; above `START_QTY_MAX` it stays blank. It
adds events, so it runs against the local live server only.

Red until G3: the page has no **Counts**, **Plants in** or `transfer-form.js`.
"""

import re
import uuid

import pytest
from playwright.sync_api import Page, expect

from cucumber.batches.models import Batch
from cucumber.batches.services import START_QTY_MAX, start_batch
from cucumber.batches.tests.conftest import a_start
from cucumber.core.tests.rows import make_plant
from cucumber.core.tests.stock import make_staff
from e2e.test_transfer import as_tech, field, fits_one_hand

pytestmark = pytest.mark.django_db(transaction=True)

__all__ = ["as_tech"]  # a fixture, used by name


def a_vessel_batch() -> int:
    starter = make_staff("tech_other", "tech")
    [batch] = start_batch(
        uuid.uuid4(), starter, make_plant(starter.pk), a_start(qty=12)
    ).batch_ids
    return batch


def test_a_tech_deflasks_vessels_into_a_new_plant_batch(
    as_tech: Page, site_url: str
) -> None:
    page = as_tech
    batch = a_vessel_batch()
    page.goto(f"{site_url}/batches/{batch}/transfer/")
    fits_one_hand(page)

    page.locator(f"{field('count_unit')}[value=plant]").check()
    page.locator(field("container_type")).select_option("pot_4in")
    page.locator(field("qty")).fill("10")
    expect(page.locator(field("qty_in"))).to_have_value("50")
    fits_one_hand(page)

    page.locator(field("qty_in")).fill("48")
    page.locator(field("stage")).select_option("A1")
    page.get_by_role("button", name="Check").click()
    expect(page.get_by_text(re.compile(r"48 plants"))).to_be_visible()
    page.get_by_role("button", name="Save").click()
    expect(page.get_by_text(re.compile(r"Transfer saved\."))).to_be_visible()

    new = Batch.objects.get(parent_batch_id=batch, origin="transfer")
    assert (new.count_unit, new.live_count) == ("plant", 48)


def test_the_prefill_stays_blank_above_the_most_a_count_may_be(
    as_tech: Page, site_url: str
) -> None:
    page = as_tech
    page.goto(f"{site_url}/batches/{a_vessel_batch()}/transfer/")
    page.locator(f"{field('count_unit')}[value=plant]").check()

    page.locator(field("qty")).fill(str(START_QTY_MAX // 5 + 1))

    expect(page.locator(field("qty_in"))).to_have_value("")
