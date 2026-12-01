"""U3.4a AC1–AC3, AC6a, F9, design §5: a recipe kept on a phone, 375 × 812.

A Tech taps Media on Home, opens a medium with no recipe, adds a component
and a unit from the recipe page without losing what they typed, saves
version 1, changes the amount (version 2), and compares the two. No
sideways scroll, 44 px targets on every page. It adds rows, so it runs
against the local live server only.

Red until G3: no `/media/` pages.
"""

import re
import uuid

import pytest
from playwright.sync_api import Locator, Page, expect

from cucumber.accounts.permissions import Role
from cucumber.batches.services import start_batch
from cucumber.batches.tests.conftest import a_start
from cucumber.core.tests.rows import make_plant
from cucumber.core.tests.stock import make_staff
from cucumber.media.tests.support import restore_media_rows
from e2e.pages import fits_the_phone, is_staging, sign_in_as, small_targets, tap

pytestmark = pytest.mark.django_db(transaction=True)

CODE = "M003"


@pytest.fixture
def as_tech(site_url: str, page: Page, account: tuple[str, str]) -> Page:
    if is_staging(site_url):
        pytest.skip("adds recipes: runs against the local live server only")
    restore_media_rows()
    sign_in_as(Role.TECH, page, site_url, account)
    return page


def fits_one_hand(page: Page) -> None:
    fits_the_phone(page)
    assert small_targets(page) == []


def field(name: str) -> str:
    return f"main [name={name}]"


def option(page: Page, name: str, label: str) -> Locator:
    return page.locator(f"main [name={name}] option", has_text=label)


def button(page: Page, value: str) -> None:
    tap(page, page.locator(f"main button[name=button][value={value}]"))


def test_a_tech_writes_a_recipe_changes_it_and_compares(
    as_tech: Page, site_url: str
) -> None:
    page = as_tech
    page.goto(f"{site_url}/")
    tap(page, page.locator("main").get_by_role("link", name="Media"))  # Home tile
    expect(page).to_have_url(f"{site_url}/media/")  # then read its layout
    fits_one_hand(page)

    tap(page, page.get_by_role("link", name=CODE))
    expect(page.get_by_text("No recipe yet")).to_be_visible()
    fits_one_hand(page)
    tap(page, page.get_by_role("link", name="Change recipe"))
    expect(page).to_have_url(re.compile(rf"/media/{CODE}/edit/$"))
    fits_one_hand(page)

    page.locator(field("base_medium")).fill("MS")
    page.locator(field("target_ph")).fill("5.8")
    page.locator(field("new_component")).fill("Zeatin")
    button(page, "add_component")
    expect(option(page, "row_0_component", "Zeatin")).to_have_count(1)  # swapped in
    expect(page.locator(field("base_medium"))).to_have_value("MS")
    page.locator(field("new_unit")).fill("µmol/L")
    button(page, "add_unit")
    expect(option(page, "row_0_unit", "µmol/L")).to_have_count(1)
    expect(page.locator(field("target_ph"))).to_have_value("5.8")

    page.locator(field("row_0_component")).select_option(label="Zeatin")
    page.locator(field("row_0_amount")).fill("0.5")
    page.locator(field("row_0_unit")).select_option(label="µmol/L")
    page.locator(field("reason")).fill("First recipe")
    page.locator(field("reason")).press("Enter")  # Enter never saves (F9)
    expect(page.locator(field("row_5_component"))).to_have_count(1)  # 3 more rows
    expect(page.get_by_text("Current recipe")).to_have_count(0)
    button(page, "save")

    expect(page.get_by_text("Current recipe").first).to_be_visible()
    expect(page.get_by_text("version 1").first).to_be_visible()
    fits_one_hand(page)

    tap(page, page.get_by_role("link", name="Change recipe"))
    page.locator(field("row_0_amount")).fill("1")
    page.locator(field("reason")).fill("More zeatin")
    button(page, "save")
    expect(page.get_by_text("version 2").first).to_be_visible()

    tap(page, page.get_by_role("link", name="Compare").first)
    expect(page.get_by_text("Changed", exact=True).first).to_be_visible()
    fits_one_hand(page)


def test_u3_4b_a_tech_comments_on_a_medium_and_reads_its_results(
    as_tech: Page, site_url: str
) -> None:
    """U3.4b AC11, AC12, AC15, AC17, design §5.1, §5.2: the post box swaps the
    comments in place (htmx); the Results link opens the results page."""
    page = as_tech
    page.goto(f"{site_url}/media/{CODE}/")
    fits_one_hand(page)

    page.locator(field("body")).fill("Browning at week 3 in the P1 jars.")
    tap(page, page.get_by_role("button", name="Post"))
    expect(page.get_by_text("Browning at week 3 in the P1 jars.")).to_be_visible()
    expect(page.locator(field("body"))).to_have_value("")
    expect(page).to_have_url(f"{site_url}/media/{CODE}/")  # swapped, not reloaded
    fits_one_hand(page)

    tap(page, page.get_by_role("link", name="Results"))
    expect(page).to_have_url(re.compile(rf"/media/{CODE}/results/$"))
    expect(page.get_by_text("How this is counted")).to_be_visible()
    fits_one_hand(page)


def test_u3_4b_the_batches_behind_a_figure_are_tapped_as_cards(
    as_tech: Page, site_url: str
) -> None:
    """U3.4b AC17, found at G5: each batch is a card on a phone, all of it the
    link, with no column off the screen."""
    page = as_tech
    tech = make_staff("tech_other", "tech")
    plant = make_plant(tech.pk)
    start_batch(uuid.uuid4(), tech, plant, a_start(media_code=CODE))
    page.goto(f"{site_url}/media/{CODE}/results/")

    tap(page, page.get_by_role("link", name="See the batches"))
    expect(page.get_by_role("cell", name="Open")).to_be_in_viewport()
    expect(page.get_by_text("Total")).to_be_visible()
    fits_one_hand(page)
