"""U0.10b AC34 and the kit fixes of design §8, at 375 × 812.

The Owner's three jobs one-handed: relabel a medium, add one, switch one off
with a reason. They change the lists, so they run locally only. The kit
fixes: the trouble banner scrolls into view (G4-7); a 400 or 404 doesn't
say "on our side" (G4-18); a plain form left sending after Stop works again
after 65 s (G4-1).
"""

import re
from collections.abc import Callable

import pytest
from playwright.sync_api import Page, expect

from cucumber.accounts.permissions import Role
from cucumber.core.tests.stock import restore_reference_rows
from e2e.conftest import HeldPosts
from e2e.pages import (
    fits_the_phone,
    is_staging,
    open_admin_page,
    sign_in_as,
    small_targets,
    tap,
)

pytestmark = pytest.mark.django_db(transaction=True)

TROUBLE = "#request-trouble"
CANT_DO_THAT = "This page can't do that. Reload and try again."
STOP_RECOVERY_MS = 65_000  # just past gunicorn's 60 s (§8)
ITEM = "/lists/media_codes/M001/"


@pytest.fixture
def on_lists(site_url: str, page: Page, account: tuple[str, str]) -> Page:
    if is_staging(site_url):
        pytest.skip("changes the lists: runs against the local live server only")
    restore_reference_rows()  # a committing test's flush emptied the lists
    sign_in_as(Role.ADMIN, page, site_url, account)
    open_admin_page(page, "Lists")
    expect(page).to_have_url(re.compile(r"/lists/$"))
    return page


def save(page: Page, form: str) -> None:
    tap(page, page.locator(f"form[action$='{form}'] button[type=submit]"))


def fits_one_hand(page: Page) -> None:
    fits_the_phone(page)
    assert small_targets(page) == []


# ------------------------------------------------------------------- AC34
def test_the_owner_relabels_a_medium(on_lists: Page) -> None:
    page = on_lists
    fits_one_hand(page)
    tap(page, page.locator(f"a[href='{ITEM}']"))
    expect(page).to_have_url(re.compile(f"{ITEM}$"))  # then read its layout
    fits_one_hand(page)

    page.get_by_label("Label").fill("MS basal")
    save(page, "/label/")

    expect(page).to_have_url(re.compile(f"{ITEM}$"))
    expect(page.locator("main h1")).to_have_text("MS basal")
    expect(page.get_by_text("Saved.")).to_be_visible()


def test_the_owner_adds_a_medium(on_lists: Page) -> None:
    page = on_lists
    tap(page, page.locator("a[href='/lists/media_codes/new-item/']"))
    expect(page).to_have_url(re.compile(r"/lists/media_codes/new-item/$"))
    fits_one_hand(page)

    page.get_by_label("Code").fill("M777")
    page.get_by_label("Label").fill("BA 2")
    save(page, "/new-item/")

    expect(page).to_have_url(re.compile(r"/lists/media_codes/M777/$"))
    expect(page.locator("main h1")).to_have_text("BA 2")


def test_the_owner_switches_a_medium_off_with_a_reason(on_lists: Page) -> None:
    page = on_lists
    tap(page, page.locator(f"a[href='{ITEM}']"))

    page.get_by_label("Reason").select_option(index=1)
    save(page, "/off/")

    expect(page).to_have_url(re.compile(f"{ITEM}$"))
    expect(page.locator("main")).to_contain_text("Off")


# ---------------------------------------------------------- kit fixes (§8)
def test_g4_7_the_banner_scrolls_into_view_on_a_long_form(
    on_lists: Page, held_post: Callable[[str], HeldPosts]
) -> None:
    page = on_lists
    page.goto(page.url.replace("/lists/", ITEM))
    viewport = page.viewport_size
    assert viewport is not None
    assert page.evaluate("document.documentElement.scrollHeight") > viewport["height"]
    held = held_post(f"{ITEM}off/")
    page.get_by_label("Reason").select_option(index=1)
    save(page, "/off/")
    held.wait_until_sent(page, 1)

    held.answer(500)

    expect(page.locator(TROUBLE)).to_be_in_viewport()
    # to_be_in_viewport ignores overlap: nothing, such as staging's sticky
    # "Practice data" strip, may sit over the banner's top edge (G4b-3).
    assert page.locator(TROUBLE).evaluate(
        "el => { const r = el.getBoundingClientRect();"
        " return el.contains(document.elementFromPoint(r.left + 8, r.top + 2)); }"
    )


@pytest.mark.parametrize("status", [400, 404])
def test_g4_18_a_400_or_404_says_reload_not_our_side(
    on_lists: Page, held_post: Callable[[str], HeldPosts], status: int
) -> None:
    page = on_lists
    page.goto(page.url.replace("/lists/", ITEM))
    held = held_post(f"{ITEM}label/")
    save(page, "/label/")
    held.wait_until_sent(page, 1)

    held.answer(status)

    expect(page.locator(TROUBLE)).to_contain_text(CANT_DO_THAT)
    expect(page.locator(TROUBLE)).not_to_contain_text("on our side")


@pytest.mark.parametrize("event", ["htmx:swapError", "htmx:onLoadError"])
def test_an_answer_that_cant_be_shown_says_not_confirmed(
    on_lists: Page, event: str
) -> None:
    """G4: the answer came, so the save may have happened: as a timeout says."""
    page = on_lists

    page.evaluate(
        "name => document.body.dispatchEvent(new CustomEvent(name, {bubbles: true}))",
        event,
    )

    expect(page.locator(TROUBLE)).to_contain_text("Not confirmed")
    expect(page.locator(TROUBLE)).not_to_contain_text("on our side")


def test_g4_1_a_plain_form_left_sending_after_stop_works_again(
    on_lists: Page, held_post: Callable[[str], HeldPosts]
) -> None:
    """Log out is a plain form (forms.js marks it sending on submit)."""
    page = on_lists
    page.clock.install()
    page.goto(page.url.replace("/lists/", "/account/"))
    held_post("/accounts/logout/")
    button = page.get_by_role("button", name="Log out")
    # Not `wait_until_sent`: its page timer is the fake clock's and never fires.
    with page.expect_request(
        lambda sent: sent.method == "POST" and sent.url.endswith("/accounts/logout/")
    ):
        tap(page, button)  # a click would wait for the held page load
    # The browser's Stop button; `window.stop()` would wait on the held load.
    page.context.new_cdp_session(page).send("Page.stopLoading")
    expect(button).to_have_attribute("aria-disabled", "true")

    page.clock.run_for(STOP_RECOVERY_MS)

    expect(button).not_to_have_attribute("aria-disabled", "true")
