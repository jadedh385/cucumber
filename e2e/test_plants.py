"""U1.1 AC15, design §11 and §13: the plant registry one-handed, at 375 × 812.
U1.2 AC17, design §11: the Admin promotes, retires and brings back a plant.

Search from any page (the icon, Q1 a), register with the duplicates step,
open the plant, correct its notes. No sideways scroll, 44 px targets. They
add plants, so they run against the local live server only. I-4: the box
updates as you type and finds a seller in the note; an ID opens only on Enter.
"""

import re

import pytest
from playwright.sync_api import Page, expect

from cucumber.accounts.permissions import Role
from cucumber.core.tests.rows import make_plant
from cucumber.core.tests.stock import make_staff, restore_reference_rows
from cucumber.ids.formats import plant_id
from e2e.pages import fits_the_phone, is_staging, sign_in_as, small_targets, tap

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def as_tech(site_url: str, page: Page, account: tuple[str, str]) -> Page:
    if is_staging(site_url):
        pytest.skip("adds plants: runs against the local live server only")
    restore_reference_rows()
    sign_in_as(Role.TECH, page, site_url, account)
    return page


def fits_one_hand(page: Page) -> None:
    fits_the_phone(page)
    assert small_targets(page) == []


def test_a_tech_searches_from_the_top_bar_icon(as_tech: Page) -> None:
    page = as_tech
    tap(page, page.locator("a.kit-search-icon"))

    expect(page).to_have_url(re.compile(r"/plants/$"))
    expect(page.locator("main input[name=q]")).to_be_focused()
    page.locator("main input[name=q]").fill("kerrii")
    page.keyboard.press("Enter")
    expect(page.get_by_text("No plant matches")).to_be_visible()
    fits_one_hand(page)


def test_i4_the_box_finds_a_seller_as_you_type_and_opens_an_id_on_enter(
    as_tech: Page, site_url: str
) -> None:
    page = as_tech
    someone = make_staff("tech_other", "tech")
    sold = make_plant(
        someone.pk, full_name="gloriosum", source="purchase", source_note="Green Leaf"
    )
    page.goto(f"{site_url}/plants/")
    box = page.locator("main input[name=q]")

    box.press_sequentially("green leaf")
    expect(page.get_by_text("Matched seller")).to_be_visible()
    expect(page).to_have_url(re.compile(r"q=green(\+|%20)leaf"))

    box.fill(plant_id(sold))
    expect(page.get_by_text(f"Matched {plant_id(sold)}")).to_be_visible()
    expect(page).to_have_url(re.compile(r"/plants/\?"))
    box.press("Enter")
    expect(page).to_have_url(re.compile(rf"/plants/{sold}/$"))


def test_a_tech_registers_after_checking_the_duplicates_and_corrects_notes(
    as_tech: Page, site_url: str
) -> None:
    page = as_tech
    someone = make_staff("tech_other", "tech")
    make_plant(someone.pk, full_name="Pink Princess")
    page.goto(f"{site_url}/plants/new/")
    page.get_by_label("Genus").select_option("PHL")
    page.get_by_label("Name").fill("pink princes")
    page.get_by_label("Yes, we have it").check()
    page.get_by_label("Source", exact=True).select_option("gift")
    tap(page, page.get_by_role("button", name="Save"))

    expect(page.get_by_text("Check these first")).to_be_visible()
    fits_one_hand(page)
    tap(page, page.get_by_role("button", name="None of these: save"))

    expect(page.get_by_text(re.compile(r"PLT-\d{4} registered\."))).to_be_visible()
    fits_one_hand(page)
    tap(page, page.get_by_role("link", name="Correct"))
    page.get_by_label("Notes").fill("In the shade house")
    tap(page, page.get_by_role("button", name="Save"))

    expect(page.get_by_text("Saved.")).to_be_visible()
    expect(page.get_by_text("In the shade house")).to_be_visible()
    fits_one_hand(page)


# ------------------------------------------------- U1.2: status moves (§11)
@pytest.fixture
def as_admin(site_url: str, page: Page, account: tuple[str, str]) -> Page:
    if is_staging(site_url):
        pytest.skip("adds plants: runs against the local live server only")
    restore_reference_rows()
    sign_in_as(Role.ADMIN, page, site_url, account)
    return page


def confirm(page: Page) -> None:
    tap(page, page.get_by_role("button", name="Confirm"))


def test_u12_the_admin_promotes_retires_and_brings_back_a_plant(
    as_admin: Page, site_url: str
) -> None:
    page = as_admin
    someone = make_staff("tech_other", "tech")
    plant = make_plant(someone.pk, full_name="gloriosum")
    page.goto(f"{site_url}/plants/{plant}/")

    tap(page, page.get_by_role("link", name="Promote"))
    expect(page.get_by_text("PHL001")).to_be_visible()
    fits_one_hand(page)
    confirm(page)
    expect(page.get_by_text("PHL001 promoted to Portfolio.")).to_be_visible()
    fits_one_hand(page)

    page.goto(f"{site_url}/plants/?q=PHL001")
    expect(page).to_have_url(re.compile(rf"/plants/{plant}/$"))

    tap(page, page.get_by_role("link", name="Retire"))
    page.get_by_label("Reason").select_option(label="No longer grown")
    page.get_by_label("Note").fill("Mother plant sold")
    fits_one_hand(page)
    confirm(page)
    expect(page.get_by_text("PHL001 retired.")).to_be_visible()

    tap(page, page.get_by_role("link", name="Bring back"))
    page.get_by_label("Note").fill("Bought a new mother plant")
    confirm(page)
    expect(page.get_by_text("PHL001 brought back as Portfolio.")).to_be_visible()
    fits_one_hand(page)
