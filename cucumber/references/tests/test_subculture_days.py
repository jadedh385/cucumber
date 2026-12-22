"""U2.2 AC16, AC17, M1, design §4.2, §5.3, §6: a stage's days between subcultures.

The Admin sets, changes and clears the days on a stage; nobody else can;
a bad value is refused with words and nothing is saved.
"""

import pytest
from django.contrib.auth.models import User
from django.test import Client

from cucumber.accounts.permissions import NotAllowed
from cucumber.accounts.tests.helpers import text
from cucumber.core.refusals import Refused
from cucumber.core.tests.trail import audit_mark, audit_rows_since
from cucumber.references.lists import (
    ALL_CHANGES,
    LIST_RULES,
    SUBCULTURE_DAYS_MAX,
    Change,
    ListName,
)
from cucumber.references.reading import all_items, item
from cucumber.references.services import set_subculture_days

pytestmark = pytest.mark.django_db

STAGE = "P2"
PAGE = f"/lists/stages/{STAGE}/"
DAYS_PAGE = f"{PAGE}days/"
NOT_A_NUMBER = "Enter a whole number."
RANGE_WORDS = "Days between subcultures must be a whole number from 1 to 365."


def days_of(code: str = STAGE) -> int | None:
    found = item(ListName.STAGES, code)
    assert found is not None
    return found.subculture_days


def audit_count(call: object) -> int:
    mark = audit_mark()
    assert callable(call)
    call()
    return len(audit_rows_since(mark, "stages"))


@pytest.fixture
def owner(admin: User) -> Client:
    client = Client()
    client.force_login(admin)
    return client


# -------------------------------------------------- M1: only stages take it
def test_only_stages_accept_subculture_days() -> None:
    takers = [n for n, r in LIST_RULES.items() if Change.SUBCULTURE_DAYS in r.allowed]

    assert takers == [ListName.STAGES]
    assert Change.SUBCULTURE_DAYS not in ALL_CHANGES


# ------------------------------------------------------ the service (F9)
def test_the_admin_sets_changes_and_clears_the_days(admin: User) -> None:
    assert days_of() is None

    assert set_subculture_days(admin, STAGE, 21).subculture_days == 21
    assert days_of() == 21
    set_subculture_days(admin, STAGE, 14)
    assert days_of() == 14
    assert set_subculture_days(admin, STAGE, None).subculture_days is None
    assert days_of() is None


def test_each_real_change_writes_one_audit_row_and_the_same_value_none(
    admin: User,
) -> None:
    assert audit_count(lambda: set_subculture_days(admin, STAGE, 21)) == 1
    assert audit_count(lambda: set_subculture_days(admin, STAGE, 21)) == 0
    assert audit_count(lambda: set_subculture_days(admin, STAGE, None)) == 1


def test_the_audit_row_names_the_person_and_the_column(admin: User) -> None:
    mark = audit_mark()

    set_subculture_days(admin, STAGE, 21)

    [row] = audit_rows_since(mark, "stages")
    assert row.actor_id == admin.pk
    assert row.after is not None
    assert row.after["default_subculture_days"] == 21


@pytest.mark.parametrize("who", ["supervisor", "tech", "read_only", "no_role"])
def test_nobody_but_the_admin_may_set_days(
    who: str, request: pytest.FixtureRequest
) -> None:
    person: User = request.getfixturevalue(who)

    with pytest.raises(NotAllowed):
        set_subculture_days(person, STAGE, 21)
    assert days_of() is None


@pytest.mark.parametrize("bad", [0, -1, SUBCULTURE_DAYS_MAX + 1])
def test_a_value_out_of_range_is_refused_with_words(admin: User, bad: int) -> None:
    mark = audit_mark()

    with pytest.raises(Refused) as caught:
        set_subculture_days(admin, STAGE, bad)

    assert caught.value.message == RANGE_WORDS
    assert days_of() is None
    assert audit_rows_since(mark, "stages") == []


def test_the_largest_allowed_value_saves(admin: User) -> None:
    set_subculture_days(admin, STAGE, SUBCULTURE_DAYS_MAX)

    assert days_of() == SUBCULTURE_DAYS_MAX


def test_an_unknown_stage_is_refused(admin: User) -> None:
    with pytest.raises(Refused) as caught:
        set_subculture_days(admin, "ZZ", 5)

    assert caught.value.rule == "list_item_unknown"


# --------------------------------------------------------- the pages (F10)
def test_the_stage_page_has_the_days_form_filled_in(owner: Client, admin: User) -> None:
    set_subculture_days(admin, STAGE, 21)

    html = text(owner.get(PAGE))

    assert "Days between subcultures" in html
    assert "Blank: batches at this stage are never listed as due" in html
    assert f'action="{DAYS_PAGE}"' in html
    assert 'value="21"' in html


def test_another_list_item_page_has_no_days_form(owner: Client) -> None:
    html = text(owner.get("/lists/media_codes/M001/"))

    assert "Days between subcultures" not in html


def test_the_lists_page_shows_each_stages_days(owner: Client, admin: User) -> None:
    set_subculture_days(admin, STAGE, 21)

    html = text(owner.get("/lists/"))

    assert "Subculture every" in html
    assert "21 days" in html
    assert "—" in html


@pytest.mark.parametrize("headers", [{}, {"HX-Request": "true"}], ids=["plain", "htmx"])
def test_a_post_saves_and_says_saved(owner: Client, headers: dict[str, str]) -> None:
    response = owner.post(DAYS_PAGE, {"days": "21"}, headers=headers)

    assert response.status_code == (204 if headers else 302)
    assert days_of() == 21
    assert "Saved." in text(owner.get(PAGE))


def test_a_blank_post_clears_the_days(owner: Client, admin: User) -> None:
    set_subculture_days(admin, STAGE, 21)

    owner.post(DAYS_PAGE, {"days": ""})

    assert days_of() is None


@pytest.mark.parametrize(
    ("typed", "words"),
    [
        ("abc", NOT_A_NUMBER),
        ("1.5", NOT_A_NUMBER),
        ("0", "Ensure this value is greater than or equal to 1."),
        ("-1", "Ensure this value is greater than or equal to 1."),
        ("366", "Ensure this value is less than or equal to 365."),
    ],
)
def test_a_bad_value_is_said_under_the_box_and_nothing_is_saved(
    owner: Client, typed: str, words: str
) -> None:
    response = owner.post(DAYS_PAGE, {"days": typed}, headers={"HX-Request": "true"})

    assert response.status_code == 422
    assert words in text(response)
    assert days_of() is None


@pytest.mark.parametrize("who", ["supervisor", "tech", "read_only"])
def test_other_roles_get_the_403_page(who: str, request: pytest.FixtureRequest) -> None:
    client = Client()
    client.force_login(request.getfixturevalue(who))

    assert client.post(DAYS_PAGE, {"days": "21"}).status_code == 403
    assert days_of() is None


def test_an_unknown_stage_or_a_list_that_takes_no_days_is_the_404_page(
    owner: Client,
) -> None:
    assert owner.post("/lists/stages/ZZ/days/", {"days": "5"}).status_code == 404
    assert owner.post("/lists/media_codes/M001/days/", {"days": "5"}).status_code == 404


def test_the_days_are_read_with_the_stages(admin: User) -> None:
    set_subculture_days(admin, STAGE, 21)

    assert all_items(ListName.STAGES)[STAGE].subculture_days == 21
