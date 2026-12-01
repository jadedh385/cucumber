"""U3.4b AC11, AC12, AC19, design §5, §5.1: the medium page's new parts, the
comments pages, the comment post and the in-use date on the edit page.

Page names (design §13): `medium_comments` (`/media/<code>/comments/`) and
`medium_comment_new` (`/media/<code>/comments/new/`, POST only). The post's
field is `body`; the edit form's new field is `in_use_from`.

Red until G3: no comments pages or field, and the services are stubs.
"""

import re

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext

from cucumber.accounts.tests.helpers import Response, text
from cucumber.batches.tests.test_batch_pages import client_of, links, words
from cucumber.core.dates import bangkok_today
from cucumber.core.tests.rows import as_int, as_system, fetch_all, insert
from cucumber.media.comments import COMMENTS_ON_MEDIUM, COMMENTS_PAGE
from cucumber.media.tests.support import (
    COMMENTS,
    OTHER_RECIPE,
    add_stock_items,
    count,
    dated_version,
    days_back,
    first_version,
    in_use_dates,
    save_next,
)
from cucumber.media.tests.test_media_pages import a_form, input_value

pytestmark = pytest.mark.django_db

CODE = "M003"
MEDIUM = f"/media/{CODE}/"
EDIT = f"/media/{CODE}/edit/"
ALL_COMMENTS = f"/media/{CODE}/comments/"
POST = f"/media/{CODE}/comments/new/"
HTMX = {"HX-Request": "true"}


@pytest.fixture(autouse=True)
def stock_items(db: None) -> None:
    add_stock_items()


@pytest.fixture
def tech_client(tech: User) -> Client:
    return client_of(tech)


@pytest.fixture
def reader(read_only: User) -> Client:
    return client_of(read_only)


def shown_date(day: object) -> str:
    """`24 Nov 2026`, as the pages write a date (U3.4a §13.12)."""
    return f"{day.day} {day:%b %Y}"  # type: ignore[attr-defined]


def html(response: Response) -> str:
    return text(response)


def raw_comment(by: int, body: str) -> int:
    with as_system():
        return as_int(
            insert(COMMENTS, {"media_code": CODE, "body": body, "created_by": by})
        )


def bodies() -> list[str]:
    return [
        str(row[0])
        for row in fetch_all(f"SELECT body FROM {COMMENTS} ORDER BY id")  # noqa: S608
    ]


# ------------------------------------------- AC19: the in-use date, shown


def test_ac19_the_current_recipe_says_from_when_it_is_in_use(
    reader: Client, tech: User
) -> None:
    dated_version(tech.pk, 1, days_back(6))

    assert f"in use from {shown_date(days_back(6))}" in words(reader.get(MEDIUM))


def test_ac19_the_version_list_gives_each_version_s_in_use_date(
    reader: Client, tech: User
) -> None:
    dated_version(tech.pk, 1, days_back(9))
    save_next(tech, OTHER_RECIPE, based_on=1, in_use_from=str(days_back(2)))

    page_words = words(reader.get(MEDIUM))

    assert shown_date(days_back(9)) in page_words
    assert shown_date(days_back(2)) in page_words


def test_f2_an_earlier_version_of_the_same_day_says_replaced_the_same_day(
    reader: Client, tech: User
) -> None:
    first_version(tech)
    save_next(tech, OTHER_RECIPE, based_on=1)  # today too

    assert "replaced the same day" in words(reader.get(MEDIUM))


# --------------------------------------------- AC19: the in-use date, edited


def test_ac19_the_edit_page_offers_today_and_names_the_earliest_day(
    tech_client: Client, tech: User
) -> None:
    dated_version(tech.pk, 1, days_back(3))

    page = tech_client.get(EDIT)

    assert input_value(page, "in_use_from") == str(bangkok_today())
    assert re.search(r'<input[^>]*type="date"[^>]*name="in_use_from"', html(page)) or (
        re.search(r'<input[^>]*name="in_use_from"[^>]*type="date"', html(page))
    )
    assert f"from {shown_date(days_back(3))}" in words(page)


def test_ac19_a_first_version_shows_today_as_text_not_a_field(
    tech_client: Client,
) -> None:
    page = tech_client.get(EDIT)

    assert input_value(page, "in_use_from") is None
    assert "today: first version" in words(page)


def test_ac19_the_posted_date_is_saved(tech_client: Client, tech: User) -> None:
    first_version(tech)
    form = a_form(based_on=1, row_0_amount="0.7", in_use_from=str(bangkok_today()))

    response = tech_client.post(EDIT, form)

    assert response.status_code == 302
    assert in_use_dates(CODE)[-1] == (2, bangkok_today())


def test_f14_a_wrong_date_shows_by_its_field_and_says_how_to_fix_it(
    tech_client: Client, tech: User
) -> None:
    dated_version(tech.pk, 1, days_back(3))
    form = a_form(based_on=1, row_0_amount="0.7", in_use_from=str(days_back(5)))

    response = tech_client.post(EDIT, form)

    assert response.status_code == 200
    assert f"The in-use date can be from {shown_date(days_back(3))} to today." in words(
        response
    )
    assert input_value(response, "in_use_from") == str(days_back(5))  # kept
    assert in_use_dates(CODE) == [(1, days_back(3))]


def test_g4_a_date_nobody_touched_is_saved_as_today(
    tech_client: Client, tech: User
) -> None:
    """A page left open overnight still holds yesterday as its default."""
    dated_version(tech.pk, 1, days_back(3))
    opened_on = str(days_back(1))
    form = a_form(
        based_on=1, row_0_amount="0.7", in_use_from=opened_on, in_use_default=opened_on
    )

    assert tech_client.post(EDIT, form).status_code == 302
    assert in_use_dates(CODE)[-1] == (2, bangkok_today())


def test_g4_a_date_the_person_changed_is_saved_as_typed(
    tech_client: Client, tech: User
) -> None:
    dated_version(tech.pk, 1, days_back(3))
    page = tech_client.get(EDIT)
    default = input_value(page, "in_use_default")
    assert default is not None
    form = a_form(
        based_on=1,
        row_0_amount="0.7",
        in_use_from=str(days_back(1)),
        in_use_default=default,
    )

    assert default == str(bangkok_today())
    assert tech_client.post(EDIT, form).status_code == 302
    assert in_use_dates(CODE)[-1] == (2, days_back(1))


# ------------------------------------- AC12: comments on the medium page


def test_ac12_the_medium_page_shows_the_newest_comments_first(
    reader: Client, tech: User
) -> None:
    first_version(tech)
    raw_comment(tech.pk, "Older note")
    raw_comment(tech.pk, "Newer note")

    page_words = words(reader.get(MEDIUM))

    assert "Comments" in page_words
    assert page_words.index("Newer note") < page_words.index("Older note")
    assert "on version 1" in page_words


def test_ac12_the_medium_page_shows_20_and_links_to_all(
    reader: Client, tech: User
) -> None:
    for number in range(COMMENTS_ON_MEDIUM + 5):
        raw_comment(tech.pk, f"Note number {number}")

    page = reader.get(MEDIUM)

    assert COMMENTS_ON_MEDIUM == 20
    assert "Note number 24" in words(page)
    assert "Note number 4 " not in f"{words(page)} "
    assert "Show all 25 comments" in words(page)
    assert ALL_COMMENTS in links(page)


def test_ac12_only_a_worker_has_the_post_box(
    tech_client: Client, reader: Client
) -> None:
    assert f'action="{POST}"' in html(tech_client.get(MEDIUM))
    assert f'action="{POST}"' not in html(reader.get(MEDIUM))
    assert 'name="body"' not in html(reader.get(MEDIUM))


def test_ac12_the_comments_page_has_50_a_page_newest_first(
    reader: Client, tech: User
) -> None:
    for number in range(COMMENTS_PAGE + 10):
        raw_comment(tech.pk, f"Note number {number}")

    first = words(reader.get(ALL_COMMENTS))
    second = words(reader.get(ALL_COMMENTS, {"page": "2"}))

    assert "Note number 59" in first
    assert "Note number 9 " not in f"{first} "
    assert "Note number 9" in second


@pytest.mark.parametrize(
    "number", ["x", "0", "-1", "--1", "²", "999", "9" * 30, "9" * 5000]
)
def test_a_bad_comments_page_number_is_never_an_error(
    reader: Client, tech: User, number: str
) -> None:
    raw_comment(tech.pk, "Only note")

    response = reader.get(ALL_COMMENTS, {"page": number})

    assert response.status_code == 200
    assert "Only note" in words(response)


def test_an_unknown_medium_s_comments_are_the_404_page(reader: Client) -> None:
    assert reader.get("/media/M999/comments/").status_code == 404


# ----------------------------------------------------- AC11: posting


def test_ac11_a_plain_post_saves_and_returns_to_the_medium(
    tech_client: Client,
) -> None:
    response = tech_client.post(POST, {"body": "Browning at week 3"})

    assert response.status_code == 302
    assert response["Location"] == MEDIUM
    assert bodies() == ["Browning at week 3"]


def test_ac11_an_htmx_post_swaps_the_comments_section(tech_client: Client) -> None:
    response = tech_client.post(POST, {"body": "Browning at week 3"}, headers=HTMX)

    assert response.status_code == 200
    assert "Browning at week 3" in words(response)
    assert "<html" not in html(response)


def test_a_refused_post_shows_by_its_field(tech_client: Client) -> None:
    plain = tech_client.post(POST, {"body": "   "})
    htmx = tech_client.post(POST, {"body": "   "}, headers=HTMX)

    assert plain.status_code == 200
    assert "Write something before posting." in words(plain)
    assert htmx.status_code == 422
    assert "Write something before posting." in words(htmx)
    assert count(COMMENTS) == 0


def test_a_too_long_post_keeps_what_was_typed(tech_client: Client) -> None:
    typed = "x" * 2001

    response = tech_client.post(POST, {"body": typed})

    assert "A comment can be 2000 characters at most." in words(response)
    assert typed in html(response)


def test_ac12_read_only_cannot_post_through_the_page(reader: Client) -> None:
    response = reader.post(POST, {"body": "Hello"})

    assert response.status_code == 403
    assert count(COMMENTS) == 0


def test_the_post_page_takes_posts_only(tech_client: Client) -> None:
    assert tech_client.get(POST).status_code == 405


def test_a_post_without_its_csrf_token_is_refused(tech: User) -> None:
    client = Client(enforce_csrf_checks=True)
    client.force_login(tech)

    response = client.post(POST, {"body": "Hello"})

    assert response.status_code == 403
    assert count(COMMENTS) == 0


def test_the_post_box_sends_its_csrf_token(tech_client: Client) -> None:
    page = html(tech_client.get(MEDIUM))
    form = re.search(rf'<form[^>]*action="{POST}".*?</form>', page, re.S)

    assert form is not None
    assert 'name="csrfmiddlewaretoken"' in form.group(0)


@pytest.mark.parametrize(
    ("typed", "unsafe"),
    [
        ("<script>alert(1)</script>", "<script>alert(1)"),
        ('"><img src=x onerror=alert(1)>', "<img src=x onerror"),
    ],
)
def test_a_comment_is_shown_as_text_never_as_markup(
    tech_client: Client, reader: Client, typed: str, unsafe: str
) -> None:
    tech_client.post(POST, {"body": typed})

    for address in (MEDIUM, ALL_COMMENTS):
        page = html(reader.get(address))
        assert unsafe not in page
        assert typed in words(reader.get(address))


def test_a_comment_keeps_its_lines_on_the_page(reader: Client, tech: User) -> None:
    raw_comment(tech.pk, "Week 3:\nbrowning")

    page = html(reader.get(MEDIUM))

    assert "whitespace-pre-wrap" in page
    assert "Week 3:\nbrowning" in page


# --------------------------------------------------------------- every page


@pytest.mark.parametrize("address", [ALL_COMMENTS])
def test_the_comments_page_is_never_cached_and_has_no_inline_script(
    reader: Client, address: str
) -> None:
    response = reader.get(address)
    cache = response["Cache-Control"]

    assert "no-cache" in cache or "no-store" in cache or "max-age=0" in cache
    assert re.search(r"<script(?![^>]*\bsrc=)[^>]*>", html(response)) is None
    assert " style=" not in html(response)


def queries_for(client: Client, address: str) -> int:
    with CaptureQueriesContext(connection) as captured:
        assert client.get(address).status_code == 200
    return len(captured.captured_queries)


@pytest.mark.parametrize("address", [MEDIUM, ALL_COMMENTS])
def test_the_pages_read_the_same_whatever_the_comments(
    reader: Client, tech: User, address: str
) -> None:
    first_version(tech)
    raw_comment(tech.pk, "One")
    once = queries_for(reader, address)
    for number in range(30):
        raw_comment(tech.pk, f"More {number}")

    assert queries_for(reader, address) == once
