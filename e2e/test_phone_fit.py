"""U0.10a AC7: every page at 375 px, for each role and none (design §6.3).

No sideways scroll; every button, menu item, list link and top-bar control
at least 44 x 44; text in every input, select and text area at least 16 px.
The pages are the ones each role reaches from Home (AC6), plus the 404 page,
the 403 page for those refused Staff, and the login page signed out.
"""

import pytest
from django.contrib.auth.models import User
from playwright.sync_api import Page

from cucumber.accounts.permissions import Role
from cucumber.batches.tests.conftest import started
from cucumber.core.tests.rows import as_system
from cucumber.core.tests.stock import make_staff, restore_reference_rows
from cucumber.plants.tests.conftest import plant_in
from e2e.conftest import E2E_PASSWORD
from e2e.pages import (
    PHONE_WIDTH,
    ROLES,
    is_staging,
    pages_within_two_taps,
    sideways_scroll,
    sign_in_as,
    small_targets,
    small_text,
)

pytestmark = pytest.mark.django_db(transaction=True)

NOT_FOUND = "/no-such-page/"
STAFF = "/staff/"
# At this name's width the line ends inside the date, where a hyphen may break.
MIDDLING_NAME = "Somchai Jaidee"
LONG_NAME = "n" * 60  # one word far wider than a phone

# Every word of a record's facts that is drawn on more than one line.
SPLIT_WORDS = """
() => {
  const split = [];
  for (const fact of document.querySelectorAll(".kit-facts dd")) {
    const walker = document.createTreeWalker(fact, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      for (const word of node.data.matchAll(/\\S+/g)) {
        const range = document.createRange();
        range.setStart(node, word.index);
        range.setEnd(node, word.index + word[0].length);
        if (range.getClientRects().length > 1) split.push(word[0]);
      }
    }
  }
  return split;
}
"""


def problems_on(page: Page, site_url: str, path: str) -> list[str]:
    page.goto(f"{site_url}{path}")
    found = [
        f"{path}: tap target under 44 x 44: {name}" for name in small_targets(page)
    ]
    found += [f"{path}: text under 16 px: {name}" for name in small_text(page)]
    if sideways_scroll(page) > PHONE_WIDTH:
        found.append(f"{path}: scrolls sideways")
    return found


@pytest.mark.parametrize("name", ROLES)
def test_every_page_fits_a_phone_held_in_one_hand(
    name: str, site_url: str, page: Page, account: tuple[str, str]
) -> None:
    role = ROLES[name]
    if role is Role.ADMIN and not site_url.startswith("https://"):
        make_staff("gene", "tech", E2E_PASSWORD)  # a person's page to check
    sign_in_as(role, page, site_url, account)
    paths = [*pages_within_two_taps(page, site_url).values(), NOT_FOUND]
    if role is not Role.ADMIN:
        paths.append(STAFF)  # the 403 page

    problems = [found for path in paths for found in problems_on(page, site_url, path)]

    assert problems == []


def test_the_login_page_fits_a_phone(site_url: str, page: Page) -> None:
    assert problems_on(page, site_url, "/accounts/login/") == []


def staff_named(name: str) -> User:
    """A person whose shown name has capitals and a space, as staff names do."""
    person = make_staff("middling", "supervisor")
    with as_system():
        User.objects.filter(pk=person.pk).update(first_name=name)
    person.refresh_from_db()
    return person


def test_a_records_facts_wrap_between_words(
    site_url: str, page: Page, account: tuple[str, str]
) -> None:
    """A word breaks only when it can't fit a line, and never widens the page."""
    if is_staging(site_url):
        pytest.skip("adds batches: runs against the local live server only")
    restore_reference_rows()
    sign_in_as(Role.TECH, page, site_url, account)
    tech = User.objects.get(first_name="e2e-tech")
    plant = plant_in("portfolio", tech.pk, sku="PHL004")
    usual = started(tech, plant)
    middling = started(staff_named(MIDDLING_NAME), plant)
    long_named = started(make_staff(LONG_NAME, "supervisor"), plant)

    for batch in (usual, middling):
        page.goto(f"{site_url}/batches/{batch}/")
        assert page.evaluate(SPLIT_WORDS) == []

    page.goto(f"{site_url}/batches/{long_named}/")
    [split] = page.evaluate(SPLIT_WORDS)
    assert split.startswith(LONG_NAME)
    assert sideways_scroll(page) == PHONE_WIDTH
