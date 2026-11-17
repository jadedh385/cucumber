"""U1.8 G2: the review page `/review/`, the home link and the batch page's line
(design §5, §6, §9, §14).

Contracts G2 fixed (where §5 left them open):

- GET `/review/` takes `week` (`2026-W47`), `person` (an account id), `batch`
  (a batch id) and `page`; 25 items a page, oldest first; "{n} match ·
  {m} waiting"; "Nothing waiting for review." when the list is empty.
- POST `/review/` (the same query string, so the filters stay) sends
  `one=<operation id>` (an item's own button), or `mark=ticked` with the ticked
  `item` values, or `mark=all` with the page's `all_on_page` values. It
  redirects (302) to the queue rebuilt from the filters, with one message:
  "{n} checked." / "Already checked: …" / "Voided, nothing to check: …".
- A whole-save refusal is the page again (200, or 422 to htmx) with its words;
  "Tick at least one entry." when nothing is ticked; an item the reviewer may
  not check or that doesn't exist: "That entry can't be checked. Nothing was
  saved.", naming nothing. A Void posted by a Supervisor is the 403 page.
- Home: a link to `/review/` "Waiting for review · {n}" / "· none" for
  Supervisor and Admin only. Batch page: "{n} not checked · Review this batch"
  linking to `/review/?batch=<id>`, n the reviewer's own.

Red until G3: the page, the home link and the batch page's line don't exist.
"""

import re
import uuid

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext

from cucumber.accounts.tests.helpers import Response, redirect_target, text
from cucumber.batches.tests.fixes import client
from cucumber.batches.tests.test_batch_pages import HTMX, batch_page, links, words
from cucumber.core.dates import iso_week
from cucumber.core.tests.stock import days_ago, intake_into_new_batch, log
from cucumber.events.models import Event, EventReview
from cucumber.events.reviews import review
from cucumber.events.services import close, void

pytestmark = pytest.mark.django_db

QUEUE = "/review/"
HOME = "/"
PAGE_SIZE = 25
CANT_CHECK = "That entry can't be checked. Nothing was saved."
BAD_FILTER = "That filter isn't valid, so it isn't used."
NOTHING_WAITING = "Nothing waiting for review."


def operation_of(event_id: int) -> uuid.UUID:
    return Event.objects.get(pk=event_id).operation_id


def ticks(response: Response) -> list[str]:
    """The operation ids the page offers to tick."""
    return re.findall(r'<input\b[^>]*name="item"[^>]*value="([^"]+)"', text(response))


def reviews() -> int:
    return EventReview.objects.count()


@pytest.fixture
def nursery(fix_plant: int, admin: User) -> int:
    """PHL004 · B001: 100 plants the Admin took in a week ago (checked)."""
    return intake_into_new_batch(admin, fix_plant, 100, occurred_at=days_ago(7, 0))


@pytest.fixture
def outs(nursery: int, tech: User) -> list[int]:
    """Three Tech Outs waiting."""
    return [log(tech, nursery, "out", qty_out=1) for _ in range(3)]


# ------------------------------------------------------------- AC2: who may open
@pytest.mark.parametrize("who", ["admin", "supervisor"])
def test_ac2_a_reviewer_opens_the_page(
    who: str, request: pytest.FixtureRequest
) -> None:
    assert client(request.getfixturevalue(who)).get(QUEUE).status_code == 200


@pytest.mark.parametrize("who", ["tech", "read_only", "no_role"])
@pytest.mark.parametrize("method", ["get", "post"])
def test_ac2_anyone_else_gets_403(
    who: str, method: str, request: pytest.FixtureRequest, outs: list[int]
) -> None:
    person = client(request.getfixturevalue(who))
    before = reviews()

    response = getattr(person, method)(QUEUE, {"one": str(operation_of(outs[0]))})

    assert response.status_code == 403
    assert reviews() == before


# ------------------------------------------------------------ AC1: the items
def test_ac1_an_item_shows_what_was_done_by_whom(
    nursery: int, tech: User, admin: User, other_supervisor: User
) -> None:
    log(other_supervisor, nursery, "out", qty_out=2, staff_id=tech.pk)
    log(tech, nursery, "out", qty_out=1)

    shown = words(client(admin).get(QUEUE))

    assert "PHL004 · B001" in shown
    assert "Out" in shown
    assert "tech_1 (entered by supervisor_2)" in shown


def test_ac1_a_void_shows_its_reason_and_what_it_voids(
    outs: list[int], tech: User, admin: User
) -> None:
    void(tech, outs[0], "void_wrong_batch")

    shown = words(client(admin).get(QUEUE))

    assert "Void" in shown
    assert "Wrong batch" in shown
    assert "voids PHL004 · B001 Out" in shown


def test_ac2_a_supervisor_sees_no_other_supervisor_s_entry(
    nursery: int, outs: list[int], supervisor: User, other_supervisor: User
) -> None:
    log(other_supervisor, nursery, "out", qty_out=1)

    response = client(supervisor).get(QUEUE)

    assert set(ticks(response)) == {str(operation_of(out)) for out in outs}


def test_ac3_an_item_shows_its_flags(nursery: int, admin: User, tech: User) -> None:
    log(admin, nursery, "count", counted_qty=100, occurred_at=days_ago(1, 9))
    log(tech, nursery, "loss", qty_out=5, reason_code="loss_rot",
        occurred_at=days_ago(2, 9))  # fmt: skip

    shown = words(client(admin).get(QUEUE))

    assert "Entered late" in shown
    assert "Dated before a count" in shown


def test_ac14_every_item_links_to_its_event_page_and_the_queue_has_no_void_form(
    outs: list[int], supervisor: User
) -> None:
    response = client(supervisor).get(QUEUE)

    for out in outs:
        assert f"/events/{out}/" in links(response)
    assert not any(link.endswith("/void/") for link in links(response))


# ---------------------------------------------------- AC4, AC5: counts and pages
def test_ac4_the_page_says_how_many_match_and_how_many_wait(
    nursery: int, outs: list[int], tech: User, other_tech: User, supervisor: User
) -> None:
    log(other_tech, nursery, "out", qty_out=1)

    shown = words(client(supervisor).get(QUEUE, {"person": tech.pk}))

    assert "3 match · 4 waiting" in shown


def test_ac5_an_empty_queue_says_so(supervisor: User) -> None:
    response = client(supervisor).get(QUEUE)

    assert NOTHING_WAITING in words(response)
    assert ticks(response) == []


def test_ac5_26_items_are_two_pages_and_past_the_end_is_the_last(
    nursery: int, tech: User, supervisor: User
) -> None:
    ids = [str(operation_of(log(tech, nursery, "out", qty_out=1))) for _ in range(26)]
    reviewer = client(supervisor)

    first = reviewer.get(QUEUE)
    second = reviewer.get(QUEUE, {"page": 2})
    past = reviewer.get(QUEUE, {"page": 999})

    assert ticks(first) == ids[:PAGE_SIZE]
    assert ticks(second) == ids[PAGE_SIZE:]
    assert ticks(past) == ids[PAGE_SIZE:]
    assert "26 match · 26 waiting" in words(first)


def test_ac5_exactly_25_items_are_one_page(
    nursery: int, tech: User, supervisor: User
) -> None:
    for _ in range(PAGE_SIZE):
        log(tech, nursery, "out", qty_out=1)

    response = client(supervisor).get(QUEUE)

    assert len(ticks(response)) == PAGE_SIZE
    assert f"{QUEUE}?page=2" not in links(response)


# ------------------------------------------------------- AC4, F16: the filters
def test_ac4_the_week_filter_on_the_page(
    nursery: int, tech: User, supervisor: User
) -> None:
    last_week = days_ago(7, 12)
    old = operation_of(log(tech, nursery, "out", qty_out=1, occurred_at=last_week))
    log(tech, nursery, "out", qty_out=1)

    response = client(supervisor).get(QUEUE, {"week": iso_week(last_week.date())})

    assert ticks(response) == [str(old)]


def test_f15_the_batch_filter_shows_a_chip_that_removes_it(
    nursery: int, outs: list[int], supervisor: User
) -> None:
    response = client(supervisor).get(QUEUE, {"batch": nursery})

    assert "Batch PHL004 · B001" in words(response)
    assert QUEUE in links(response)  # the chip's ✕: the queue without the batch


@pytest.mark.parametrize(
    "bad",
    [{"week": "2026-W99"}, {"week": "9999-W52"}, {"week": "0001-W01"},
     {"week": "soon"}, {"person": "abc"}, {"batch": "-1"},
     {"batch": "999999999"}, {"person": "999999999"}],
)  # fmt: skip
def test_f16_a_bad_filter_is_dropped_with_words_never_a_500(
    bad: dict[str, str], outs: list[int], supervisor: User
) -> None:
    response = client(supervisor).get(QUEUE, bad)

    assert response.status_code == 200
    assert BAD_FILTER in words(response)
    assert len(ticks(response)) == len(outs)  # the rest still applies: nothing


def test_f16_a_bad_page_number_is_the_first_page(
    outs: list[int], supervisor: User
) -> None:
    response = client(supervisor).get(QUEUE, {"page": "x"})

    assert response.status_code == 200
    assert len(ticks(response)) == len(outs)


def test_s6_the_person_list_shows_names_only(outs: list[int], supervisor: User) -> None:
    page = text(client(supervisor).get(QUEUE))
    options = re.findall(r"<option\b[^>]*>([^<]*)</option>", page)

    assert "tech_1" in options
    assert not any("@" in option for option in options)


# ------------------------------------------------------ AC7, AC8: marking checked
def test_ac7_one_item_s_own_button(outs: list[int], supervisor: User) -> None:
    operation_id = operation_of(outs[0])

    response = client(supervisor).post(QUEUE, {"one": str(operation_id)}, follow=True)

    assert "1 checked." in words(response)
    assert EventReview.objects.filter(event_id=outs[0], reviewer=supervisor).exists()
    assert str(operation_id) not in ticks(response)


def test_ac8_the_ticked_items(outs: list[int], supervisor: User) -> None:
    ticked = [str(operation_of(out)) for out in outs[:2]]

    response = client(supervisor).post(
        QUEUE, {"mark": "ticked", "item": ticked}, follow=True
    )

    assert "2 checked." in words(response)
    assert ticks(response) == [str(operation_of(outs[2]))]


def test_ac17_all_on_this_page(outs: list[int], supervisor: User) -> None:
    every = [str(operation_of(out)) for out in outs]

    response = client(supervisor).post(
        QUEUE, {"mark": "all", "all_on_page": every}, follow=True
    )

    assert "3 checked." in words(response)
    assert NOTHING_WAITING in words(response)


def test_f9_the_mark_redirects_to_the_same_filters(
    outs: list[int], tech: User, supervisor: User
) -> None:
    response = client(supervisor).post(
        f"{QUEUE}?person={tech.pk}&page=1", {"one": str(operation_of(outs[0]))}
    )

    assert response.status_code == 302
    path, query = redirect_target(response)
    assert path == QUEUE
    assert query["person"] == [str(tech.pk)]


def test_ac8_one_checked_meanwhile_is_named_and_the_rest_save(
    outs: list[int], supervisor: User, admin: User
) -> None:
    review(admin, operation_of(outs[1]))
    every = [str(operation_of(out)) for out in outs]

    shown = words(
        client(supervisor).post(QUEUE, {"mark": "ticked", "item": every}, follow=True)
    )

    assert "2 checked." in shown
    assert "Already checked: " in shown and "PHL004 · B001" in shown


def test_ac6_one_voided_meanwhile_is_named(
    outs: list[int], tech: User, supervisor: User
) -> None:
    void(tech, outs[0], "void_duplicate_entry")

    shown = words(
        client(supervisor).post(QUEUE, {"one": str(operation_of(outs[0]))}, follow=True)
    )

    assert "Voided, nothing to check: " in shown


def test_ac10_a_double_tap_saves_once_and_says_already_checked(
    outs: list[int], supervisor: User
) -> None:
    reviewer = client(supervisor)
    form = {"one": str(operation_of(outs[0]))}

    reviewer.post(QUEUE, form)
    second = reviewer.post(QUEUE, form, follow=True)

    assert EventReview.objects.filter(event_id=outs[0]).count() == 1
    assert "Already checked: " in words(second)


def test_nothing_ticked_says_so(outs: list[int], supervisor: User) -> None:
    response = client(supervisor).post(QUEUE, {"mark": "ticked"})

    assert response.status_code == 200
    assert "Tick at least one entry." in words(response)


@pytest.mark.parametrize("bad", ["not-a-uuid", "", "1; DROP TABLE events"])
def test_f8_a_bad_id_is_a_form_error_and_nothing_is_written(
    bad: str, outs: list[int], supervisor: User
) -> None:
    before = reviews()

    response = client(supervisor).post(
        QUEUE, {"mark": "ticked", "item": [str(operation_of(outs[0])), bad]}
    )

    assert response.status_code == 200
    assert reviews() == before


def test_f8_more_than_25_is_refused(nursery: int, tech: User, supervisor: User) -> None:
    ids = [str(operation_of(log(tech, nursery, "out", qty_out=1))) for _ in range(26)]
    before = reviews()

    response = client(supervisor).post(QUEUE, {"mark": "ticked", "item": ids})

    assert "Mark at most 25 entries at a time." in words(response)
    assert reviews() == before


# ------------------------------------------- AC8, AC9, S-1: refused, nothing named
def test_s1_an_item_not_the_reviewer_s_is_refused_naming_nothing(
    fix_plant: int,
    admin: User,
    outs: list[int],
    supervisor: User,
    other_supervisor: User,
) -> None:
    hidden = intake_into_new_batch(admin, fix_plant, 10)  # PHL004 · B002
    theirs = operation_of(log(other_supervisor, hidden, "out", qty_out=1))
    every = [*(str(operation_of(out)) for out in outs), str(theirs)]
    before = reviews()

    response = client(supervisor).post(QUEUE, {"mark": "ticked", "item": every})

    assert response.status_code == 200
    assert CANT_CHECK in words(response)
    assert "B002" not in words(response)
    assert reviews() == before


def test_s1_an_unknown_id_gets_the_same_words(
    outs: list[int], supervisor: User
) -> None:
    response = client(supervisor).post(QUEUE, {"one": str(uuid.uuid4())})

    assert CANT_CHECK in words(response)


def test_s1_a_refusal_to_htmx_is_422(
    nursery: int, supervisor: User, other_supervisor: User
) -> None:
    theirs = operation_of(log(other_supervisor, nursery, "out", qty_out=1))

    response = client(supervisor).post(QUEUE, {"one": str(theirs)}, headers=HTMX)

    assert response.status_code == 422
    assert CANT_CHECK in words(response)


def test_ac9_a_void_posted_by_a_supervisor_is_403(
    outs: list[int], tech: User, supervisor: User
) -> None:
    the_void = void(tech, outs[0], "void_duplicate_entry")
    before = reviews()

    response = client(supervisor).post(QUEUE, {"one": str(the_void.operation_id)})

    assert response.status_code == 403
    assert reviews() == before


# ------------------------------------------------------------------ S-7: CSRF
def test_s7_a_post_without_the_csrf_token_is_refused(
    outs: list[int], supervisor: User
) -> None:
    strict = Client(enforce_csrf_checks=True)
    strict.force_login(supervisor)
    before = reviews()

    for address in (QUEUE, f"/events/{outs[0]}/review/"):
        assert (
            strict.post(address, {"one": str(operation_of(outs[0]))}).status_code == 403
        )
    assert reviews() == before


# ------------------------------------------------------------ AC17: the phone
def test_ac17_tick_all_asks_first_and_the_bar_stays_in_reach(
    outs: list[int], supervisor: User
) -> None:
    page = text(client(supervisor).get(QUEUE))

    button = re.search(r'<button\b[^>]*value="all"[^>]*>', page)
    assert button and "hx-confirm=" in button.group(0)
    assert "Mark all on this page checked (3)" in words_of(page)
    assert "sticky" in page
    assert page.count('name="all_on_page"') == len(outs)


def words_of(page: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", page).split())


# ---------------------------------------------------------------- the queries
def queries_to_open(who: User) -> int:
    with CaptureQueriesContext(connection) as queries:
        assert client(who).get(QUEUE).status_code == 200
    return len(queries)


def test_the_page_takes_the_same_queries_for_1_or_25_items(
    fix_plant: int, admin: User, tech: User, supervisor: User
) -> None:
    """One batch or 25 batches on the page: no query per item (§4.1, A-6)."""
    first = intake_into_new_batch(admin, fix_plant, 5)
    log(tech, first, "out", qty_out=1)
    one = queries_to_open(supervisor)
    for _ in range(PAGE_SIZE - 1):
        log(tech, intake_into_new_batch(admin, fix_plant, 5), "out", qty_out=1)

    assert queries_to_open(supervisor) == one


# --------------------------------------------------------- AC16, F22: home link
def home_link(who: User) -> str:
    shown = words(client(who).get(HOME))
    found = re.search(r"Waiting for review · (\w+)", shown)
    return found.group(1) if found else ""


def test_ac16_the_home_link_has_the_reviewer_s_own_count(
    nursery: int, outs: list[int], supervisor: User, other_supervisor: User, admin: User
) -> None:
    log(other_supervisor, nursery, "out", qty_out=1)

    assert home_link(supervisor) == "3"
    assert home_link(admin) == "4"
    assert QUEUE in links(client(supervisor).get(HOME))


def test_ac16_the_home_link_equals_the_page_total(
    outs: list[int], supervisor: User
) -> None:
    shown = words(client(supervisor).get(QUEUE))

    assert f"{home_link(supervisor)} match · {home_link(supervisor)} waiting" in shown


def test_ac16_none_waiting_says_none(supervisor: User) -> None:
    assert home_link(supervisor) == "none"


@pytest.mark.parametrize("who", ["tech", "read_only", "no_role"])
def test_f22_no_link_and_no_count_for_anyone_else(
    who: str, outs: list[int], request: pytest.FixtureRequest
) -> None:
    person = client(request.getfixturevalue(who))

    with CaptureQueriesContext(connection) as queries:
        response = person.get(HOME)

    assert QUEUE not in links(response)
    assert "Waiting for review" not in words(response)
    assert not any(
        "event_reviews" in query["sql"] for query in queries.captured_queries
    )


# ------------------------------------------------- AC11, F17: the batch page line
def test_f17_the_batch_page_says_how_many_wait_and_links_to_the_queue(
    nursery: int, outs: list[int], supervisor: User
) -> None:
    response = client(supervisor).get(batch_page(nursery))

    assert "3 not checked · Review this batch" in words(response)
    assert f"{QUEUE}?batch={nursery}" in links(response)


def test_a8_the_batch_page_s_number_is_the_reviewer_s_own(
    nursery: int, outs: list[int], supervisor: User, other_supervisor: User
) -> None:
    log(other_supervisor, nursery, "out", qty_out=1)

    assert "3 not checked" in words(client(supervisor).get(batch_page(nursery)))


def test_f17_no_line_when_nothing_waits(nursery: int, supervisor: User) -> None:
    assert "Review this batch" not in words(client(supervisor).get(batch_page(nursery)))


@pytest.mark.parametrize("who", ["tech", "read_only"])
def test_f17_no_line_for_anyone_else(
    who: str, nursery: int, outs: list[int], request: pytest.FixtureRequest
) -> None:
    shown = words(client(request.getfixturevalue(who)).get(batch_page(nursery)))

    assert "Review this batch" not in shown


def test_f17_a_closed_batch_still_links_to_its_waiting_entries(
    fix_plant: int, admin: User, tech: User, supervisor: User
) -> None:
    batch = intake_into_new_batch(admin, fix_plant, 1)
    log(tech, batch, "out", qty_out=1)
    close(uuid.uuid4(), admin, batch)

    assert f"{QUEUE}?batch={batch}" in links(client(supervisor).get(batch_page(batch)))
