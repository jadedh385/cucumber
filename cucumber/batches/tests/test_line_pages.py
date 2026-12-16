"""U2.1 AC1–AC12, F5–F7, F11, F13, F14 (design §5, §6, §10): the line page, its
links from the batch and plant pages, and who may open it.

Contracts G2 fixed (where §5 left them open): the four sections are headed
"Stages", "Now", "Contamination" and "Timeline", in that order; the figures read
"Thrown away: 40 plants · 3 vessels" (units alphabetical) and "Quarantined: 8
vessels"; a stage row reads "<stage> · <date> · <n> days · <batch>"; the line
page has no form field; the timeline's rows link to `/events/<id>/`.

Red until G3: the page does not exist yet.
"""

import re
import uuid

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext

from cucumber.accounts.tests.helpers import Response, redirect_target, text
from cucumber.batches.pages import name_of
from cucumber.batches.tests.conftest import VOID_REASON, batch_of, written
from cucumber.batches.tests.growth_measured import (
    ago,
    event_on,
    jars,
    started_on,
    subcultured,
)
from cucumber.batches.tests.line_stock import (
    Stock,
    built_line,
    contaminate,
    lost,
    reason_of,
    released,
)
from cucumber.batches.tests.test_batch_pages import (
    batch_page,
    client_of,
    field_names,
    links,
    words,
)
from cucumber.core.tests.stock import days_ago, log
from cucumber.events.models import Action, Event
from cucumber.events.moves import transfer
from cucumber.events.services import close, correct, void
from cucumber.events.subculture import quarantine
from cucumber.events.tests.test_move_services import a_move
from cucumber.plants.tests.conftest import plant_in

pytestmark = pytest.mark.django_db

SECTIONS = ["Stages", "Now", "Contamination", "Timeline"]
PAGE_ROWS = 100  # Q1
IMPORTED = "Imported from V.2: this line is not in the growth figures."
NONE_YET = "No contamination recorded."


def line_page(top: int, **query: object) -> str:
    return f"/batches/{top}/line/" + (
        "?" + "&".join(f"{k}={v}" for k, v in query.items()) if query else ""
    )


def plant_page(plant: int) -> str:
    return f"/plants/{plant}/"


@pytest.fixture
def plant(user: int) -> int:
    return plant_in("portfolio", user, sku="PHL004")


@pytest.fixture
def stock(tech: User, plant: int) -> Stock:
    return built_line(tech, plant)


@pytest.fixture
def reader(read_only: User) -> Client:
    return client_of(read_only)


def section(page: Response, name: str) -> str:
    """The page's words from heading `name` to the next heading."""
    assert page.status_code == 200
    found = words(page)
    start = -1
    for each in SECTIONS[: SECTIONS.index(name) + 1]:
        start = re.search(rf"\b{each}\b", found[start + 1 :]).start() + start + 1  # type: ignore[union-attr]
    later = SECTIONS[SECTIONS.index(name) + 1 :]
    stop = re.search(rf"\b({'|'.join(later)})\b", found[start + 1 :]) if later else None
    return found[start : start + 1 + stop.start()] if stop else found[start:]


def without_dates(found: str) -> str:
    """The words minus ISO dates, which hold digits of their own."""
    return re.sub(r"\d{4}-\d{2}-\d{2}", "", found)


def timeline_events(page: Response) -> list[int]:
    """The event ids the timeline links to, in the order shown."""
    html = text(page)
    after = re.search(r">\s*Timeline\b", html)
    assert after, "no Timeline heading"
    return [int(n) for n in re.findall(r'href="/events/(\d+)/"', html[after.end() :])]


# ------------------------------------------------ AC1, F5, §6: the address


def test_ac1_the_page_lists_exactly_the_line_s_batches(
    reader: Client, stock: Stock
) -> None:
    page = reader.get(line_page(stock.top))

    assert page.status_code == 200
    assert f"Line of {name_of(batch_of(stock.top))}" in words(page)
    shown = set(re.findall(r'href="/batches/(\d+)/"', text(page)))
    assert shown == {str(b) for b in stock.batches}  # the other line is not there


def test_ac1_the_other_line_has_its_own_page(reader: Client, stock: Stock) -> None:
    page = reader.get(line_page(stock.other_top))

    assert page.status_code == 200
    assert str(stock.top) not in set(re.findall(r'href="/batches/(\d+)/"', text(page)))


@pytest.mark.parametrize("member", ["first_child", "split_child", "transfer_child"])
def test_f5_a_batch_with_a_parent_goes_to_its_top_s_line(
    reader: Client, stock: Stock, member: str
) -> None:
    page = reader.get(line_page(getattr(stock, member), page=3))

    assert page.status_code == 302
    assert redirect_target(page) == (line_page(stock.top), {})


@pytest.mark.parametrize("address", ["/batches/999999/line/", "/batches/abc/line/"])
def test_no_such_batch_is_a_404(reader: Client, address: str) -> None:
    assert reader.get(address).status_code == 404


def test_the_page_is_read_only_and_not_cached(reader: Client, stock: Stock) -> None:
    page = reader.get(line_page(stock.top))

    assert reader.post(line_page(stock.top)).status_code == 405
    assert "no-store" in page["Cache-Control"] or "no-cache" in page["Cache-Control"]


# ------------------------------------------------------------ AC2: no writes


def test_ac2_no_form_and_a_view_writes_no_row(reader: Client, stock: Stock) -> None:
    before = written()

    page = reader.get(line_page(stock.top))

    assert page.status_code == 200
    assert field_names(page) == set()
    assert written() == before


# -------------------------------------------------------------- AC3: timeline


def test_ac3_the_timeline_is_oldest_first_and_names_each_action(
    reader: Client, stock: Stock
) -> None:
    page = reader.get(line_page(stock.top))

    shown = timeline_events(page)
    expected = list(
        Event.objects.filter(batch_id__in=stock.batches)
        .order_by("occurred_at", "id")
        .values_list("id", flat=True)
    )
    assert shown == expected
    for action in [
        "Intake",
        "Stage Change",
        "Subculture",
        "Split",
        "Quarantine",
        "Transfer",
    ]:
        assert action in section(page, "Timeline")


def test_ac3_each_row_has_its_batch_date_and_who(reader: Client, stock: Stock) -> None:
    found = section(reader.get(line_page(stock.top)), "Timeline")

    assert name_of(batch_of(stock.second_child)) in found
    assert ago(60).isoformat() in found
    assert "tech_1" in found or "Tech" in found


def test_ac4_a_voided_contamination_says_so_and_is_not_counted(
    reader: Client, supervisor: User, tech: User, stock: Stock
) -> None:
    event = contaminate(tech, stock.top, 4, note="a mistake")
    void(supervisor, event, VOID_REASON)

    page = reader.get(line_page(stock.top))

    assert "Contamination (voided)" in section(page, "Timeline")
    assert event in timeline_events(page)
    assert "a mistake" not in section(page, "Contamination")
    assert "Thrown away" not in section(page, "Contamination")


# ------------------------------------------------------------- AC5: stages


def test_ac5_each_stage_with_its_date_days_and_batch(
    reader: Client, stock: Stock
) -> None:
    found = section(reader.get(line_page(stock.top)), "Stages")

    assert (
        f"P1 · {ago(40).isoformat()} · 20 days · {name_of(batch_of(stock.top))}"
        in found
    )
    assert f"P2 · {ago(20).isoformat()} · 20 days" in found
    assert f"A1 · {ago(5).isoformat()} · 15 days" in found
    assert "Saleable: not yet" in found


def test_ac5_a_closed_line_that_never_sold_says_not_reached(
    reader: Client, supervisor: User, tech: User, plant: int
) -> None:
    top = jars(tech, plant, days=3, qty=1)
    log(tech, top, "out", qty_out=1, reason_code="out_given_away")
    close(uuid.uuid4(), supervisor, top)

    assert "Saleable: not reached" in section(reader.get(line_page(top)), "Stages")


def test_ac5_a_corrected_date_shows_on_the_page(
    reader: Client, supervisor: User, tech: User, plant: int
) -> None:
    top = started_on(tech, plant, 20, stage_code="P0")
    from cucumber.batches.tests.growth_measured import moved

    correct(
        supervisor, moved(tech, top, "P1", days=6), "correction_wrong_date",
        occurred_at=days_ago(3, 9),
    )  # fmt: skip

    assert ago(3).isoformat() in section(reader.get(line_page(top)), "Stages")


def test_f2_the_page_never_shows_negative_days(
    reader: Client, tech: User, plant: int
) -> None:
    top = started_on(tech, plant, 30, stage_code="P0", qty=100)
    transfer(uuid.uuid4(), tech, top, a_move(qty=1, stage_code="A1", media_code=None))
    [carried] = Event.objects.filter(action=Action.TRANSFER, batch__parent_batch=top)
    event_on(carried.pk, ago(20))
    subcultured(tech, top, days=10, stage_code="P2")

    found = section(reader.get(line_page(top)), "Stages")

    assert "-" not in re.sub(r"\d{4}-\d{2}-\d{2}", "", found).replace(" - ", " ")
    assert "A1 · " + ago(20).isoformat() + " · — " in found


# ----------------------------------------------------------- F7: imported


def test_f7_an_imported_line_says_it_is_not_in_the_growth_figures(
    reader: Client, tech: User, plant: int
) -> None:
    top = started_on(tech, plant, 30, note="V2 PHL004/A/P1 Kim")

    assert IMPORTED in section(reader.get(line_page(top)), "Stages")


def test_f7_a_line_made_here_does_not_say_it(reader: Client, stock: Stock) -> None:
    assert IMPORTED not in words(reader.get(line_page(stock.top)))


# ---------------------------------------------- AC6, AC7, AC9, F11: contamination


def test_ac6_the_log_shows_each_row_with_batch_units_reason_and_note(
    reader: Client, tech: User, stock: Stock
) -> None:
    event = contaminate(tech, stock.top, 3, days=2, note="white fuzz")

    found = section(reader.get(line_page(stock.top)), "Contamination")

    assert reason_of(event) in found
    assert "white fuzz" in found
    assert "3 vessels" in found
    assert "Quarantine" in found
    assert name_of(batch_of(stock.second_child)) in found


def test_ac6_the_rows_link_to_their_event_pages(reader: Client, stock: Stock) -> None:
    page = reader.get(line_page(stock.top))
    quarantine_row = Event.objects.get(
        batch_id=stock.second_child, action=Action.QUARANTINE
    ).pk

    assert f"/events/{quarantine_row}/" in links(page)


def test_ac7_plants_and_vessels_are_never_one_sum(
    reader: Client, tech: User, plant: int
) -> None:
    top = jars(tech, plant, days=5)
    [plants] = subcultured(
        tech, top, children=1, per_child=50, count_unit="plant", stage_code="P1"
    )
    contaminate(tech, plants, 40)
    contaminate(tech, top, 3)

    found = section(reader.get(line_page(top)), "Contamination")

    assert "Thrown away: 40 plants · 3 vessels" in found
    assert "43" not in without_dates(found)


def test_f11_8_quarantined_then_8_lost_is_not_16(
    reader: Client, tech: User, plant: int
) -> None:
    top = jars(tech, plant, days=5)
    [apart] = quarantine(uuid.uuid4(), tech, top, 8).batch_ids
    lost(tech, apart, 8)

    found = section(reader.get(line_page(top)), "Contamination")

    assert "Quarantined: 8 vessels" in found
    assert "Thrown away: 8 vessels" in found
    assert "16" not in without_dates(found)


def test_f10_a_loss_after_release_is_not_in_the_log(
    reader: Client, tech: User, stock: Stock
) -> None:
    released(tech, stock.quarantined, days=2)
    event = lost(tech, stock.quarantined, 1, note="later rot")

    page = reader.get(line_page(stock.top))

    assert "later rot" not in section(page, "Contamination")
    assert event in timeline_events(page)  # still a timeline row


def test_ac9_a_clean_line_says_so(reader: Client, stock: Stock) -> None:
    found = section(reader.get(line_page(stock.other_top)), "Contamination")

    assert NONE_YET in found
    assert "Thrown away" not in found


# ----------------------------------------------------------------- AC8: Now


def test_ac8_now_lists_open_batches_with_stage_location_count_and_quarantine(
    reader: Client, stock: Stock
) -> None:
    found = section(reader.get(line_page(stock.top)), "Now")

    assert name_of(batch_of(stock.quarantined)) in found
    assert "Quarantined" in found
    assert "Lab" in found and "Nursery" in found
    assert "P1" in found and "A1" in found
    assert "vessels" in found


def test_ac8_a_closed_batch_is_not_in_now_but_is_in_the_timeline(
    reader: Client, supervisor: User, tech: User, stock: Stock
) -> None:
    log(tech, stock.split_child, "out", qty_out=1, reason_code="out_given_away")
    close(uuid.uuid4(), supervisor, stock.split_child)

    page = reader.get(line_page(stock.top))

    assert name_of(batch_of(stock.split_child)) not in section(page, "Now")
    assert name_of(batch_of(stock.split_child)) in section(page, "Timeline")


def test_ac1_the_heading_counts_batches_and_open_ones(
    reader: Client, stock: Stock
) -> None:
    assert "6 batches, 6 open" in words(reader.get(line_page(stock.top)))


# ------------------------------------------------------- F6: moved units


def test_f6_a_transfer_to_another_line_names_it_and_adds_no_batch(
    reader: Client, tech: User, stock: Stock
) -> None:
    [other] = transfer(
        uuid.uuid4(), tech, stock.other_top, a_move(qty=1, stage_code="A1")
    ).batch_ids  # a Nursery batch of the other line
    transfer(
        uuid.uuid4(), tech, stock.second_child,
        a_move(qty=1, destination_id=other, stage_code="A1", media_code=None),
    )  # fmt: skip

    page = reader.get(line_page(stock.top))

    assert f"to {name_of(batch_of(other))}" in section(page, "Timeline")
    assert str(other) not in set(re.findall(r'href="/batches/(\d+)/"', text(page)))


# ------------------------------------------------------------ F13: voided top


def test_f13_a_voided_top_says_voided_and_shows_the_timeline(
    reader: Client, supervisor: User, tech: User, plant: int
) -> None:
    top = jars(tech, plant, days=2)
    void(
        supervisor,
        Event.objects.get(batch_id=top, action=Action.INTAKE).pk,
        VOID_REASON,
    )

    page = reader.get(line_page(top))

    assert page.status_code == 200
    assert "Voided" in words(page)
    assert "Started" not in words(page)
    assert "(voided)" in section(page, "Timeline")


# ----------------------------------------------- F9, Q1, F14: timeline paging


@pytest.fixture
def long_line(tech: User, plant: int) -> int:
    top = jars(tech, plant, days=3)
    for number in range(PAGE_ROWS + 5):  # the Intake and 105 counts: 2 pages
        log(tech, top, "count", counted_qty=90 + number % 5)
    return top


def test_f9_100_rows_a_page_oldest_first_with_a_link_to_the_latest(
    reader: Client, long_line: int
) -> None:
    first = reader.get(line_page(long_line))
    second = reader.get(line_page(long_line, page=2))

    assert len(timeline_events(first)) == PAGE_ROWS
    assert len(timeline_events(second)) == 6
    assert max(timeline_events(first)) < min(timeline_events(second))
    assert "page 1 of 2" in section(first, "Timeline")
    assert line_page(long_line, page=2) in links(first)
    assert "Latest" in section(first, "Timeline")


@pytest.mark.parametrize("asked", ["abc", "0", "99"])
def test_f9_a_page_that_is_not_there_is_the_first_or_last(
    reader: Client, long_line: int, asked: str
) -> None:
    page = reader.get(line_page(long_line, page=asked))

    assert page.status_code == 200
    assert len(timeline_events(page)) in (PAGE_ROWS, 6)


def test_f14_a_backdated_correction_sits_beside_its_original_as_on_the_batch_page(
    reader: Client, supervisor: User, tech: User, stock: Stock
) -> None:
    event = log(tech, stock.top, "count", counted_qty=80)
    fix = correct(
        supervisor, event, "correction_wrong_date", occurred_at=days_ago(2, 9)
    ).event_ids[0]

    line = timeline_events(reader.get(line_page(stock.top)))
    on_batch = [
        int(n)
        for n in re.findall(
            r'href="/events/(\d+)/"', text(reader.get(batch_page(stock.top)))
        )
    ]

    assert {event, fix} <= set(line)
    assert [e for e in line if e in on_batch and e in {event, fix}] == [
        e for e in reversed(on_batch) if e in {event, fix}
    ]


# ----------------------------------------------------- AC10: who may open it


@pytest.mark.parametrize("who", ["tech", "supervisor", "admin", "read_only"])
def test_ac10_every_role_may_open_the_page_and_the_plant_page(
    request: pytest.FixtureRequest, who: str, stock: Stock
) -> None:
    client = client_of(request.getfixturevalue(who))

    assert client.get(line_page(stock.top)).status_code == 200
    assert client.get(plant_page(stock.plant)).status_code == 200


def test_ac10_a_person_with_no_role_gets_the_403_page(
    no_role: User, stock: Stock
) -> None:
    assert client_of(no_role).get(line_page(stock.top)).status_code == 403


def test_ac10_a_visitor_who_is_not_signed_in_is_sent_to_sign_in(stock: Stock) -> None:
    page = Client().get(line_page(stock.top))

    assert page.status_code == 302
    assert "/login" in page["Location"]


# ------------------------------------------------------------ AC11: the links


@pytest.mark.parametrize(
    "member", ["top", "first_child", "split_child", "quarantined", "transfer_child"]
)
def test_ac11_a_batch_page_links_to_its_line(
    reader: Client, stock: Stock, member: str
) -> None:
    page = reader.get(batch_page(getattr(stock, member)))

    assert f"Line of {name_of(batch_of(stock.top))}" in words(page)
    assert line_page(stock.top) in links(page)


def test_ac11_the_plant_page_lists_each_line_once(reader: Client, stock: Stock) -> None:
    page = reader.get(plant_page(stock.plant))

    assert "Lines" in words(page)
    assert re.findall(r'href="(/batches/\d+/line/)"', text(page)) == [
        line_page(stock.other_top),  # newest first
        line_page(stock.top),
    ]
    assert "A1" in words(page)  # the furthest stage of the first line


def test_ac11_the_plant_page_has_no_lines_table_for_a_plant_with_no_batch(
    reader: Client, plant: int
) -> None:
    page = reader.get(plant_page(plant))

    assert page.status_code == 200
    assert "/line/" not in text(page)


def test_ac11_the_plant_page_shows_thrown_away_by_unit(
    reader: Client, tech: User, stock: Stock
) -> None:
    contaminate(tech, stock.top, 3)

    page = reader.get(plant_page(stock.plant))

    assert line_page(stock.top) in links(page)
    assert "3 vessels" in words(page)


def test_f13_a_voided_line_is_not_in_the_plant_page_table(
    reader: Client, supervisor: User, stock: Stock
) -> None:
    void(
        supervisor,
        Event.objects.get(batch_id=stock.other_top, action=Action.INTAKE).pk,
        VOID_REASON,
    )

    shown = links(reader.get(plant_page(stock.plant)))

    assert line_page(stock.top) in shown
    assert line_page(stock.other_top) not in shown


def test_ac11_the_line_page_links_back_to_the_plant(
    reader: Client, stock: Stock
) -> None:
    assert plant_page(stock.plant) in links(reader.get(line_page(stock.top)))


# -------------------------------------------------------------- AC12: queries


def reads(client: Client, address: str) -> int:
    with CaptureQueriesContext(connection) as captured:
        assert client.get(address).status_code == 200
    return len(captured.captured_queries)


def grown(tech: User, plant: int, children: int) -> int:
    top = jars(tech, plant, days=5, qty=500)
    subcultured(tech, top, used=children, children=children, stage_code="P1")
    return top


def test_ac12_the_number_of_queries_does_not_grow_with_the_line(
    reader: Client, tech: User, plant: int
) -> None:
    small, large = (
        grown(tech, plant, 2),
        grown(tech, plant, 20),
    )  # 20 is the most a session makes
    reader.get(line_page(small))  # first request pays for the session

    assert reads(reader, line_page(small)) == reads(reader, line_page(large))


def test_ac12_the_page_reads_13_queries_and_what_every_page_pays(
    reader: Client, tech: User, plant: int
) -> None:
    """Design §4.2 counts 13 for the page's own work. Measured at G3, the rest is
    1 for `read_line`'s own permission check and 7 the framework charges every
    signed-in page (session, user, password check, the view's permission check,
    and 3 to save the session); the G2 figure of 2 left those out."""
    top = grown(tech, plant, 2)
    reader.get(line_page(top))

    assert reads(reader, line_page(top)) == 13 + 1 + 7


def test_ac12_the_plant_page_does_not_read_a_query_per_line(
    reader: Client, tech: User, plant: int
) -> None:
    first = grown(tech, plant, 2)
    reader.get(plant_page(plant))
    few = reads(reader, plant_page(plant))
    for _ in range(4):
        grown(tech, plant, 2)

    page = reader.get(plant_page(plant))
    assert line_page(first) in links(page)
    assert reads(reader, plant_page(plant)) == few
