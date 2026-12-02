"""U1.3 AC13, AC15, AC16, AC19, AC22, design §11: batches one-handed, 375 × 812.

A Supervisor starts a batch on a plant (with the check step), splits part of
it, splits the rest, is asked to close the empty parent, closes it, and sees
no empty batch left on the list. No sideways scroll, 44 px targets on every
page. It adds batches, so it runs against the local live server only.

Red until G3: the plant page has no Start button yet.

U1.11: a Supervisor changes a batch's container (red until U1.11 G3).
"""

import re

import pytest
from playwright.sync_api import Page, expect

from cucumber.accounts.permissions import Role
from cucumber.batches.tests.conftest import started
from cucumber.core.tests.rows import make_plant
from cucumber.core.tests.stock import make_staff, restore_reference_rows
from e2e.pages import fits_the_phone, is_staging, sign_in_as, small_targets, tap

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def as_supervisor(site_url: str, page: Page, account: tuple[str, str]) -> Page:
    if is_staging(site_url):
        pytest.skip("adds batches: runs against the local live server only")
    restore_reference_rows()
    sign_in_as(Role.SUPERVISOR, page, site_url, account)
    return page


def fits_one_hand(page: Page) -> None:
    fits_the_phone(page)
    assert small_targets(page) == []


def field(name: str) -> str:
    return f"main [name={name}]"


def test_a_supervisor_starts_splits_and_closes_a_batch(
    as_supervisor: Page, site_url: str
) -> None:
    page = as_supervisor
    plant = make_plant(make_staff("tech_other", "tech").pk)
    page.goto(f"{site_url}/plants/{plant}/")

    tap(page, page.get_by_role("link", name="Start a batch"))
    expect(page.get_by_role("heading", name="Start a batch")).to_be_visible()
    fits_one_hand(page)
    page.locator(field("location")).select_option("lab")
    page.locator(field("stage")).select_option("P2")
    page.locator(field("media_code")).select_option("M001")  # U1.7 AC17
    page.locator("main input[name=count_unit][value=vessel]").check()
    page.locator(field("container_type")).select_option("magenta_box")
    page.locator(field("qty")).fill("12")
    page.locator(field("plants_per_vessel")).fill("5")
    tap(page, page.get_by_role("button", name="Check"))
    expect(page.get_by_text(re.compile(r"B001 will start in the Lab"))).to_be_visible()
    fits_one_hand(page)
    tap(page, page.get_by_role("button", name="Save"))
    expect(
        page.get_by_text(re.compile(r"B001 started with 12 vessels"))
    ).to_be_visible()
    fits_one_hand(page)

    tap(page, page.get_by_role("link", name="Split"))
    page.locator(field("qty")).fill("4")
    page.locator(field("note")).fill("pre-order for Kim")
    tap(page, page.get_by_role("button", name="Confirm"))
    expect(
        page.get_by_text(re.compile(r"Split 4 vessels into .* B002"))
    ).to_be_visible()

    tap(page, page.get_by_role("link", name="Split"))
    page.locator(field("qty")).fill("8")
    page.locator(field("note")).fill("new protocol")
    tap(page, page.get_by_role("button", name="Confirm"))
    expect(page.get_by_text(re.compile(r"B001 is at 0\. Close it\?"))).to_be_visible()
    fits_one_hand(page)
    tap(page, page.get_by_role("button", name="Confirm"))
    expect(page.get_by_text(re.compile(r"B001 closed\."))).to_be_visible()

    page.goto(f"{site_url}/batches/empty/")
    expect(page.get_by_text("No empty batches are open.")).to_be_visible()
    fits_one_hand(page)


def test_the_estimate_is_greyed_out_unless_the_unit_is_vessel(
    as_supervisor: Page, site_url: str
) -> None:
    page = as_supervisor
    plant = make_plant(make_staff("tech_other", "tech").pk)
    page.goto(f"{site_url}/plants/{plant}/batches/new/")
    estimate = page.locator(field("plants_per_vessel"))
    unit = "main input[name=count_unit][value={}]"

    expect(estimate).to_be_disabled()
    expect(page.get_by_text("Only for vessels")).to_be_visible()
    page.locator(unit.format("vessel")).check()
    expect(estimate).to_be_enabled()
    estimate.fill("5")
    for other in ("mg", "seed", "plant"):
        page.locator(unit.format(other)).check()
        expect(estimate).to_be_disabled()
        expect(estimate).to_have_value("")
        page.locator(unit.format("vessel")).check()
        expect(estimate).to_be_enabled()
        estimate.fill("5")

    # Still right after Check, then Change (the form is swapped by htmx).
    page.locator(field("location")).select_option("lab")
    page.locator(field("stage")).select_option("P2")
    page.locator(field("media_code")).select_option("M001")  # U1.7 AC17
    page.locator(field("container_type")).select_option("magenta_box")
    page.locator(field("qty")).fill("12")
    tap(page, page.get_by_role("button", name="Check"))
    expect(page.get_by_text(re.compile(r"will start in the Lab"))).to_be_visible()
    tap(page, page.get_by_role("button", name="Change"))
    expect(estimate).to_be_enabled()
    expect(estimate).to_have_value("5")
    page.locator(unit.format("mg")).check()
    expect(estimate).to_be_disabled()


def test_u1_11_a_supervisor_changes_a_batch_s_container_on_a_phone(
    as_supervisor: Page, site_url: str
) -> None:
    """U1.11 S1, S3, design §5, §6: Change container, check, save, and the
    change listed on the batch page; a long reason wraps."""
    page = as_supervisor
    tech = make_staff("tech_other", "tech")
    batch = started(tech, make_plant(tech.pk))
    page.goto(f"{site_url}/batches/{batch}/")

    tap(page, page.get_by_role("link", name="Change container"))
    expect(page.get_by_role("heading", name="Change container")).to_be_visible()
    fits_one_hand(page)
    page.locator(field("container_type")).select_option("jar")
    page.locator(field("plants_per_vessel")).fill("6")
    page.locator(field("note")).fill("Picked the wrong size " + "x" * 80)
    tap(page, page.get_by_role("button", name="Check"))
    expect(page.get_by_text(re.compile(r"from Magenta box to Jar"))).to_be_visible()
    fits_one_hand(page)
    tap(page, page.get_by_role("button", name="Save"))

    expect(page.get_by_text(re.compile(r"B001 is now in Jar\."))).to_be_visible()
    expect(page.get_by_text("Container changes")).to_be_visible()
    expect(page.get_by_text("Magenta box → Jar")).to_be_visible()
    fits_one_hand(page)
