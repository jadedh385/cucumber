"""U1.8 G2: what the queue links to (design §4.3, §5, §9, §14).

AC11 / F18 the event page's "Checked by NAME, DATE" and its "Mark checked";
AC12 / F19 the Correct link per item, agreeing with the event page; F20 / A-2 /
A-3 the way back from Correct, rebuilt by `queue_url` from the queue's own
filters, never an address from the client; AC15 "Moved in".

Contracts G2 fixed: the queue's Correct link is
`/events/<id>/correct/?back=<the queue's query string>`; the Correct page keeps
`back` in a hidden input and its Cancel goes to the same rebuilt address.
`queue_url(query: QueryDict) -> str` is in `batches/review_forms.py`.
`/events/<id>/review/` takes `note` and redirects (302) to the event page.

Red until G3: the links, `queue_url`, the event page's mark and the label.
"""

import html
import re
import uuid
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from django.contrib.auth.models import User
from django.http import QueryDict

from cucumber.accounts.tests.helpers import Response, redirect_target, text
from cucumber.batches.review_forms import queue_url
from cucumber.batches.tests.conftest import started
from cucumber.batches.tests.fixes import client, correct_form, event_page
from cucumber.batches.tests.test_batch_pages import batch_page, links, words
from cucumber.core.dates import bangkok_today
from cucumber.core.refusals import MESSAGES
from cucumber.core.tests.stock import intake_into_new_batch, log
from cucumber.events.models import Event, EventReview
from cucumber.events.moves import Move, transfer
from cucumber.events.services import close, split

pytestmark = pytest.mark.django_db

QUEUE = "/review/"
EVIL_BACKS = [
    "//evil.example",
    "https://evil.example/review/",
    "/admin/",
    "javascript:alert(1)",
    "page=2%0d%0aSet-Cookie:%20x=1",
    "page=2\r\nLocation: https://evil.example",
    "next=https://evil.example",
    "week=//evil.example&page=2",
]


def operation_of(event_id: int) -> uuid.UUID:
    return Event.objects.get(pk=event_id).operation_id


def mark_url(event: int) -> str:
    return f"/events/{event}/review/"


def correct_links(response: Response) -> set[str]:
    return {link for link in links(response) if "/correct/" in link}


def correct_link_for(response: Response, event: int) -> str | None:
    found = [
        link
        for link in correct_links(response)
        if urlsplit(link).path == event_page(event, "correct")
    ]
    return found[0] if found else None


def on_this_site_queue_or_batch(location: str, batch: int) -> bool:
    """The only places Correct may return to."""
    parts = urlsplit(location)
    return (
        not parts.scheme
        and not parts.netloc
        and parts.path in (QUEUE, batch_page(batch))
        and "\r" not in location
        and "\n" not in location
        and "evil" not in location
    )


def date_words() -> str:
    """Today as the event page writes a check's date: `17 Nov 2026`."""
    today = bangkok_today()
    return f"{today.day} {today:%b %Y}"


# ------------------------------------------------- AC11, F18: the event page
def test_ac11_the_event_page_marks_one_entry_checked_with_a_note(
    fix_out: int, supervisor: User
) -> None:
    reviewer = client(supervisor)
    assert "Not checked" in words(reviewer.get(event_page(fix_out)))

    response = reviewer.post(mark_url(fix_out), {"note": "  counted twice  "})

    assert response.status_code == 302
    assert redirect_target(response)[0] == event_page(fix_out)
    shown = words(reviewer.get(event_page(fix_out)))
    assert f"Checked by supervisor_1, {date_words()}" in shown
    assert "counted twice" in shown
    assert EventReview.objects.get(event_id=fix_out).note == "counted twice"


def test_s3_a_note_too_long_is_refused_on_the_event_page(
    fix_out: int, supervisor: User
) -> None:
    response = client(supervisor).post(mark_url(fix_out), {"note": "x" * 501})

    assert response.status_code == 200
    assert MESSAGES["reason_note_too_long"] in words(response)
    assert not EventReview.objects.filter(event_id=fix_out).exists()


def test_s3_a_note_is_shown_escaped(fix_out: int, supervisor: User) -> None:
    reviewer = client(supervisor)
    reviewer.post(mark_url(fix_out), {"note": "<script>alert(1)</script>"})

    page = text(reviewer.get(event_page(fix_out)))

    assert "<script>alert(1)</script>" not in page
    assert "&lt;script&gt;" in page


def test_s7_marking_an_unknown_event_is_404(fix_out: int, supervisor: User) -> None:
    reviewer = client(supervisor)

    assert reviewer.post(mark_url(10**9), {"note": ""}).status_code == 404
    assert reviewer.post(mark_url(fix_out), {"note": ""}).status_code == 302


def test_s7_the_event_page_mark_has_the_same_scope(
    fix_batch: int, supervisor: User, other_supervisor: User
) -> None:
    """No form shown for an entry the reviewer may not check, and a post is refused."""
    theirs = log(other_supervisor, fix_batch, "out", qty_out=1)
    reviewer = client(supervisor)

    assert mark_url(theirs) not in text(reviewer.get(event_page(theirs)))
    response = reviewer.post(mark_url(theirs), {"note": ""})

    assert response.status_code in (200, 403)
    assert not EventReview.objects.filter(event_id=theirs).exists()


def test_ac11_a_checked_entry_offers_no_mark(fix_out: int, supervisor: User) -> None:
    reviewer = client(supervisor)
    assert mark_url(fix_out) in text(reviewer.get(event_page(fix_out)))

    reviewer.post(mark_url(fix_out), {"note": ""})

    assert mark_url(fix_out) not in text(reviewer.get(event_page(fix_out)))


# ------------------------------------------------------- AC12, F19: Correct links
def test_ac12_a_one_event_item_links_to_correct_with_the_way_back(
    fix_out: int, tech: User, supervisor: User
) -> None:
    response = client(supervisor).get(QUEUE, {"person": tech.pk})

    link = correct_link_for(response, fix_out)
    assert link is not None
    assert parse_qs(urlsplit(link).query)["back"] == [f"person={tech.pk}"]


def test_f19_a_split_item_has_no_correct_link_but_links_to_its_events(
    fix_batch: int, tech: User, supervisor: User
) -> None:
    the_split = split(uuid.uuid4(), tech, fix_batch, 2, "too crowded")

    response = client(supervisor).get(QUEUE)

    for event in the_split.event_ids:
        assert correct_link_for(response, event) is None
        assert event_page(event) in links(response)


def test_f19_the_queue_s_correct_link_agrees_with_the_event_page(
    fix_plant: int, admin: User, tech: User, supervisor: User, fix_out: int
) -> None:
    """For each one-event item: a Correct link exactly when the event page has one."""
    closed = intake_into_new_batch(admin, fix_plant, 1)
    on_closed = log(tech, closed, "out", qty_out=1)
    close(uuid.uuid4(), admin, closed)
    reviewer = client(supervisor)
    queue = reviewer.get(QUEUE)

    for event in (fix_out, on_closed):
        on_event_page = event_page(event, "correct") in links(
            reviewer.get(event_page(event))
        )
        assert (correct_link_for(queue, event) is not None) == on_event_page
    assert correct_link_for(queue, on_closed) is None


# ------------------------------------------------------ F20: the way back
def test_f20_the_correct_page_keeps_back_and_cancel_goes_to_the_queue(
    fix_out: int, tech: User, supervisor: User
) -> None:
    back = urlencode({"person": tech.pk, "page": 1})

    response = client(supervisor).get(event_page(fix_out, "correct"), {"back": back})

    page = text(response)
    assert re.search(r'<input\b[^>]*name="back"', page)
    assert any(
        urlsplit(link).path == QUEUE
        and parse_qs(urlsplit(link).query) == {"person": [str(tech.pk)], "page": ["1"]}
        for link in map(html.unescape, links(response))
    )


def test_f20_after_a_correct_it_returns_to_the_same_filters_and_page(
    fix_out: int, tech: User, supervisor: User
) -> None:
    back = urlencode({"person": tech.pk, "page": 1})
    reviewer = client(supervisor)

    response = reviewer.post(event_page(fix_out, "correct"), correct_form(2, back=back))

    assert response.status_code == 302
    path, query = redirect_target(response)
    assert (path, query) == (QUEUE, {"person": [str(tech.pk)], "page": ["1"]})
    queue = reviewer.get(path, {"person": tech.pk})
    assert str(operation_of(fix_out)) not in text(queue)


def test_f20_without_back_correct_returns_to_the_batch_page(
    fix_out: int, fix_batch: int, supervisor: User
) -> None:
    response = client(supervisor).post(event_page(fix_out, "correct"), correct_form(2))

    assert redirect_target(response)[0] == batch_page(fix_batch)


@pytest.mark.parametrize("back", EVIL_BACKS)
def test_f20_a_back_from_the_client_never_leaves_the_queue_or_the_batch(
    back: str, fix_out: int, fix_batch: int, supervisor: User
) -> None:
    response = client(supervisor).post(
        event_page(fix_out, "correct"), correct_form(2, back=back)
    )

    assert response.status_code == 302
    assert on_this_site_queue_or_batch(response["Location"], fix_batch)


@pytest.mark.parametrize("back", EVIL_BACKS)
def test_f20_no_link_on_the_correct_page_leaves_the_site(
    back: str, fix_out: int, fix_batch: int, supervisor: User
) -> None:
    response = client(supervisor).get(event_page(fix_out, "correct"), {"back": back})

    for link in links(response):
        parts = urlsplit(link)
        assert (parts.scheme, parts.netloc) == ("", ""), link
        assert not link.startswith("//"), link


# ------------------------------------------------------- A-3: `queue_url`
def test_a3_queue_url_keeps_the_valid_filters(tech: User, fix_batch: int) -> None:
    query = QueryDict(f"week=2026-W47&person={tech.pk}&batch={fix_batch}&page=3")

    address = queue_url(query)

    assert urlsplit(address).path == QUEUE
    assert parse_qs(urlsplit(address).query) == {
        "week": ["2026-W47"],
        "person": [str(tech.pk)],
        "batch": [str(fix_batch)],
        "page": ["3"],
    }


@pytest.mark.parametrize(
    "query",
    ["next=//evil.example", "week=//evil.example", "person=abc", "batch=-1",
     "page=%0d%0aSet-Cookie:x", "week=2026-W99", "url=https://evil.example"],
)  # fmt: skip
def test_a3_queue_url_drops_what_isn_t_a_valid_filter(query: str) -> None:
    address = queue_url(QueryDict(query))

    assert address in (QUEUE, f"{QUEUE}?")
    assert not set("\r\n") & set(address)


def test_a3_queue_url_of_nothing_is_the_queue() -> None:
    assert queue_url(QueryDict("")) in (QUEUE, f"{QUEUE}?")


# ---------------------------------------------------------- AC15: "Moved in"
def test_ac15_the_correct_page_for_a_transfer_in_says_moved_in(
    fix_plant: int, tech: User, supervisor: User
) -> None:
    source = started(tech, fix_plant, qty=24)
    moved = uuid.uuid4()
    transfer(moved, tech, source, Move(10, None, "A1", None))
    arrived = Event.objects.get(operation_id=moved, qty_in__gt=0)

    shown = words(client(supervisor).get(event_page(arrived.pk, "correct")))

    assert "Moved in" in shown
    assert "Started with" not in shown


def test_ac15_a_start_s_intake_still_says_started_with(
    fix_batch: int, supervisor: User
) -> None:
    intake = Event.objects.get(batch_id=fix_batch, action="intake")

    assert "Started with" in words(
        client(supervisor).get(event_page(intake.pk, "correct"))
    )
