"""U5.1a AC3, AC6, AC7, AC9, design §5, §6: the Metrics page, the batches
behind each line, and the Home tile.

Page names (design §15): `metrics` (`/metrics/?by=&from=&to=`) and
`metrics_batches` (`/metrics/batches/?by=&key=&unit=&from=&to=&page=`).
"""

import html
import re
import uuid
from datetime import date, timedelta
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext

from cucumber.accounts.tests.helpers import Response, text

# U5.8a: vessels count as plants in reports; with no number, one plant each.
from cucumber.batches.tests.conftest import started_unnumbered as started
from cucumber.batches.tests.measured import (
    contaminate,
    five_batches,
    five_used_55_made,
    on_day,
)
from cucumber.batches.tests.test_batch_pages import client_of, links, words
from cucumber.core.dates import bangkok_today, iso_week, week_words
from cucumber.events.services import split
from cucumber.plants.tests.conftest import plant_in

pytestmark = pytest.mark.django_db

METRICS = "/metrics/"
BATCHES = "/metrics/batches/"
TABLES = ["plant", "medium", "week", "staff", "output"]
BAD_DATE = "Enter the date as day, month and year."
BACKWARDS = "The first date is after the last date."
NO_BATCHES = "No batches put on between these dates."
NO_OUTPUT = "Nothing was made by subculture between these dates."
DENIED = "You don't have access to this page."
PAGE_SIZE = 50
PLANT_TABLE = {"by": "plant"}  # U5.3: `/metrics/` alone is the Dashboard


@pytest.fixture
def plant(user: int) -> int:
    return plant_in("portfolio", user, sku="PHL004")


@pytest.fixture
def reader(read_only: User) -> Client:
    return client_of(read_only)


@pytest.fixture
def boss(supervisor: User) -> Client:
    return client_of(supervisor)


def queries_of(response: Response, path: str) -> list[dict[str, str]]:
    """The query of each link to `path` on the page, one value per name."""
    found = [urlsplit(html.unescape(each)) for each in links(response)]
    return [
        {name: values[-1] for name, values in parse_qs(each.query).items()}
        for each in found
        if each.path == path
    ]


def batches_url(**query: object) -> str:
    return f"{BATCHES}?{urlencode(query)}"


def lines(response: Response) -> list[str]:
    """The batches-page address of each line's link."""
    return [batches_url(**query) for query in queries_of(response, BATCHES)]


def field_value(response: Response, name: str) -> str:
    tag = re.search(rf'<input[^>]*name="{name}"[^>]*>', text(response))
    assert tag is not None, f"no {name} field"
    value = re.search(r'value="([^"]*)"', tag.group())
    return value[1] if value else ""


def twelve_weeks_start() -> date:
    """The Monday 11 weeks before this week's."""
    today = bangkok_today()
    return today - timedelta(days=today.weekday(), weeks=11)


# ------------------------------------------------------------- the table


@pytest.mark.parametrize(
    ("by", "label"), [("plant", "PHL004"), ("medium", "M001"), ("week", " Week ")]
)
def test_ac1_a_line_with_its_figure(
    reader: Client, tech: User, plant: int, by: str, label: str
) -> None:
    batches = five_batches(tech, plant)
    contaminate(tech, batches[0], 5)

    page = reader.get(METRICS, {"by": by})

    assert page.status_code == 200
    assert label in words(page)
    assert "5.0 % (5 of 100)" in words(page)
    assert "5 batches, 5 still open" in words(page)


def test_the_plant_table_s_lines_are_by_plant(
    reader: Client, tech: User, plant: int
) -> None:
    started(tech, plant)

    [query] = queries_of(reader.get(METRICS, PLANT_TABLE), BATCHES)

    assert (query["by"], query["key"], query["unit"]) == (
        "plant",
        str(plant),
        "plant",
    )


def test_ac6_below_the_minimum_only_the_count(
    reader: Client, tech: User, plant: int
) -> None:
    for _ in range(4):
        started(tech, plant)

    page = reader.get(METRICS, PLANT_TABLE)

    assert "Not enough batches yet (4 of 5)" in words(page)
    assert " % (" not in words(page)
    assert len(lines(page)) == 1  # AC7: linked all the same


def test_ac4_the_output_table(reader: Client, tech: User, plant: int) -> None:
    five_used_55_made(tech, started(tech, plant))

    page_words = words(reader.get(METRICS, {"by": "output"}))

    assert week_words(bangkok_today()) in page_words
    assert "55 made" in page_words
    assert " % (" not in page_words


@pytest.mark.parametrize(
    ("by", "message"),
    [(by, NO_OUTPUT if by == "output" else NO_BATCHES) for by in TABLES],
)
def test_an_empty_range_says_so(boss: Client, by: str, message: str) -> None:
    assert message in words(boss.get(METRICS, {"by": by}))


@pytest.mark.parametrize("by", TABLES)
def test_the_table_s_own_link_is_marked_current(boss: Client, by: str) -> None:
    page = text(boss.get(METRICS, {"by": by}))
    current = [
        tag
        for tag in re.findall(r"<a\b[^>]*>", page)
        if 'aria-current="page"' in tag and "by=" in tag
    ]

    assert len(current) == 1
    assert f"by={by}" in current[0]


def test_how_this_is_counted_is_said_in_words(reader: Client) -> None:
    page_words = words(reader.get(METRICS, PLANT_TABLE))

    assert "How this is counted" in page_words
    assert "units thrown away or quarantined" in page_words
    assert "never put on a medium" in page_words
    assert "imported from V.2" in page_words


# ------------------------------------------------------- AC3: staff


def test_ac3_a_reviewer_sees_everyone_by_name_a_to_z(
    boss: Client, tech: User, other_tech: User, plant: int
) -> None:
    contaminate(other_tech, started(other_tech, plant), 12)
    started(tech, plant)

    page_words = words(boss.get(METRICS, {"by": "staff"}))

    assert page_words.index("tech_1") < page_words.index("tech_2")  # F9


def test_ac3_a_tech_sees_only_their_own_line(
    tech: User, other_tech: User, plant: int
) -> None:
    started(tech, plant)
    started(other_tech, plant)

    page = client_of(tech).get(METRICS, {"by": "staff"})

    assert page.status_code == 200
    assert "tech_2" not in words(page)
    assert [query["key"] for query in queries_of(page, BATCHES)] == [str(tech.pk)]


@pytest.mark.parametrize("path", [METRICS, BATCHES])
def test_ac3_read_only_is_refused_the_staff_pages(
    reader: Client, tech: User, plant: int, path: str
) -> None:
    started(tech, plant)

    response = reader.get(path, {"by": "staff", "key": str(tech.pk), "unit": "vessel"})

    assert response.status_code == 403
    assert DENIED in words(response)
    assert "tech_1" not in words(response)


def test_ac3_read_only_is_refused_before_a_bad_date(reader: Client) -> None:
    response = reader.get(METRICS, {"by": "staff", "from": "abc"})

    assert response.status_code == 403


def test_f7_a_tech_is_refused_another_s_batches(
    tech: User, other_tech: User, plant: int
) -> None:
    started(other_tech, plant)

    response = client_of(tech).get(
        BATCHES, {"by": "staff", "key": str(other_tech.pk), "unit": "vessel"}
    )

    assert response.status_code == 403
    assert "tech_2" not in words(response)


@pytest.mark.parametrize(
    ("fixture", "shown"),
    [("admin", True), ("supervisor", True), ("tech", True), ("read_only", False)],
)
def test_ac3_the_by_staff_link(
    request: pytest.FixtureRequest, fixture: str, shown: bool
) -> None:
    page = client_of(request.getfixturevalue(fixture)).get(METRICS)

    tables = {query.get("by") for query in queries_of(page, METRICS)}
    # a link with no `?` has no query, so ask for the others by name
    assert ("staff" in tables) is shown
    assert {"medium", "week", "output"} <= tables


# ------------------------------------------------- AC7: the batches behind


@pytest.mark.parametrize("by", TABLES)
def test_ac7_every_line_opens_its_batches(
    boss: Client, tech: User, plant: int, by: str
) -> None:
    batches = five_batches(tech, plant)
    contaminate(tech, batches[0], 3)
    five_used_55_made(tech, batches[1])

    found = lines(boss.get(METRICS, {"by": by}))

    assert found
    for address in found:
        assert boss.get(address).status_code == 200


def test_ac7_the_batch_list_shows_each_batch_and_the_line_s_total(
    reader: Client, tech: User, plant: int
) -> None:
    batches = five_batches(tech, plant)
    contaminate(tech, batches[0], 3)
    [address] = lines(reader.get(METRICS, PLANT_TABLE))

    page = reader.get(address)

    assert {f"/batches/{batch}/" for batch in batches} <= links(page)
    assert "Total 100 3" in words(page)
    assert "3.0 % (3 of 100)" in words(page)
    assert "tech_1" not in words(page)


def test_ac7_the_output_batch_list_totals_units_made(
    reader: Client, tech: User, plant: int
) -> None:
    five_used_55_made(tech, started(tech, plant))
    [address] = lines(reader.get(METRICS, {"by": "output"}))

    assert "Total 55" in words(reader.get(address))


def test_ac7_past_50_batches_the_total_is_over_every_page(
    reader: Client, tech: User, plant: int
) -> None:
    batches = [started(tech, plant) for _ in range(PAGE_SIZE + 1)]
    [address] = lines(reader.get(METRICS, PLANT_TABLE))

    first, second = reader.get(address), reader.get(f"{address}&page=2")

    def listed(page: Response) -> set[str]:
        return {each for each in links(page) if re.fullmatch(r"/batches/\d+/", each)}

    assert (len(listed(first)), len(listed(second))) == (PAGE_SIZE, 1)
    assert listed(first) | listed(second) == {f"/batches/{b}/" for b in batches}
    assert "Total 612 0" in words(first)
    assert "Total 612 0" in words(second)


@pytest.mark.parametrize("number", ["abc", "0", "99"])
def test_a_bad_page_number_is_not_an_error(
    reader: Client, tech: User, plant: int, number: str
) -> None:
    started(tech, plant)
    [address] = lines(reader.get(METRICS, PLANT_TABLE))

    assert reader.get(f"{address}&page={number}").status_code == 200


# ------------------------------------------------------------- AC9: dates


def test_q3_the_page_opens_on_the_last_12_weeks(
    reader: Client, tech: User, plant: int
) -> None:
    inside, outside = started(tech, plant), started(tech, plant)
    on_day(inside, twelve_weeks_start())
    on_day(outside, twelve_weeks_start() - timedelta(days=1))

    page = reader.get(METRICS, PLANT_TABLE)
    [address] = lines(page)

    assert field_value(page, "from") == twelve_weeks_start().isoformat()
    assert field_value(page, "to") == bangkok_today().isoformat()
    assert f"/batches/{inside}/" in links(reader.get(address))
    assert f"/batches/{outside}/" not in links(reader.get(address))


def test_ac9_empty_fields_mean_all_time_and_the_links_keep_it(
    reader: Client, tech: User, plant: int
) -> None:
    old = started(tech, plant)
    on_day(old, twelve_weeks_start() - timedelta(weeks=4))

    page = reader.get(METRICS, {"by": "plant", "from": "", "to": ""})
    [address] = lines(page)

    assert f"/batches/{old}/" in links(reader.get(address))


def test_ac9_a_chosen_range_goes_into_the_links(
    reader: Client, tech: User, plant: int
) -> None:
    batch = started(tech, plant)
    on_day(batch, date(2026, 11, 18))
    chosen = {"from": "2026-11-18", "to": "2026-11-19"}

    [query] = queries_of(reader.get(METRICS, {**PLANT_TABLE, **chosen}), BATCHES)

    assert {name: query[name] for name in chosen} == chosen


@pytest.mark.parametrize(
    ("query", "message"),
    [
        ({"from": "abc"}, BAD_DATE),
        ({"to": "2026-13-01"}, BAD_DATE),
        ({"from": "2026-11-20", "to": "2026-11-19"}, BACKWARDS),
    ],
)
def test_ac9_bad_dates_say_so_and_show_no_figures(
    reader: Client, tech: User, plant: int, query: dict[str, str], message: str
) -> None:
    five_batches(tech, plant)

    page = reader.get(METRICS, query)

    assert page.status_code == 200
    assert message in words(page)
    assert lines(page) == []


# --------------------------------------------------------- the query string


@pytest.mark.parametrize(
    "address",
    [
        f"{METRICS}?by=nonsense",
        f"{METRICS}?by=",
        BATCHES,
        f"{BATCHES}?by=nonsense&key=M001&unit=vessel",
        f"{BATCHES}?by=medium&unit=vessel",
        f"{BATCHES}?by=medium&key=M001",
        f"{BATCHES}?by=medium&key=M999&unit=vessel",
        f"{BATCHES}?by=medium&key=M001&unit=jar",
        f"{BATCHES}?by=plant&key={'9' * 40}&unit=vessel",
        f"{BATCHES}?by=plant&key=%27%3B%20DROP%20TABLE%20batches%3B--&unit=vessel",
        f"{BATCHES}?by=medium&key=M001&unit=vessel&from=abc",
    ],
)
def test_a_bad_query_is_the_404_page(
    boss: Client, tech: User, plant: int, address: str
) -> None:
    started(tech, plant)

    assert boss.get(address).status_code == 404


# --------------------------------------------------------------- every page


def week_batches() -> str:
    return batches_url(by="week", key=iso_week(bangkok_today()), unit="plant")


@pytest.mark.parametrize("path", [METRICS, "batches"])
def test_the_pages_are_get_only_never_cached_and_have_no_inline_script(
    reader: Client, tech: User, plant: int, path: str
) -> None:
    started(tech, plant)
    address = week_batches() if path == "batches" else path

    response = reader.get(address)
    cache = response["Cache-Control"]

    assert reader.post(address).status_code == 405
    assert "no-cache" in cache or "no-store" in cache or "max-age=0" in cache
    assert re.search(r"<script(?![^>]*\bsrc=)[^>]*>", text(response)) is None
    assert " style=" not in text(response)


def reads(client: Client, address: str) -> int:
    with CaptureQueriesContext(connection) as captured:
        assert client.get(address).status_code == 200
    return len(captured.captured_queries)


@pytest.mark.parametrize("by", TABLES)
def test_f10_300_batches_read_no_more_than_5(
    boss: Client, tech: User, plant: int, by: str
) -> None:
    first = five_batches(tech, plant)[0]
    split(uuid.uuid4(), tech, first, 2, "one level")
    five_used_55_made(tech, first)
    once = reads(boss, f"{METRICS}?by={by}")
    for _ in range(295):
        started(tech, plant)

    assert reads(boss, f"{METRICS}?by={by}") == once


# ------------------------------------------------------------------- Home


@pytest.mark.parametrize(
    ("fixture", "shown"),
    [("admin", True), ("tech", True), ("read_only", True), ("no_role", False)],
)
def test_q4_a_home_tile(
    request: pytest.FixtureRequest, fixture: str, shown: bool
) -> None:
    home = client_of(request.getfixturevalue(fixture)).get("/")

    assert (METRICS in links(home)) is shown
