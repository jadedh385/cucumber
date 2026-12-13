"""U5.1b AC7, AC9–AC17, design §5, §6: the three growth tables on the Metrics
page and what is behind each line.
"""

import html
import re
from urllib.parse import parse_qsl, urlsplit

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext

from cucumber.accounts.tests.helpers import Response, text

# U5.8a: vessels count as plants in reports; with no number, one plant each.
from cucumber.batches.tests.conftest import started_unnumbered as started
from cucumber.batches.tests.growth_measured import (
    ago,
    jars,
    moved,
    started_on,
    subcultured,
)
from cucumber.batches.tests.test_batch_pages import client_of, links, words
from cucumber.batches.tests.test_metric_pages import (
    BACKWARDS,
    BAD_DATE,
    BATCHES,
    DENIED,
    METRICS,
    batches_url,
    field_value,
    lines,
    queries_of,
    twelve_weeks_start,
)
from cucumber.plants.tests.conftest import plant_in

pytestmark = pytest.mark.django_db

TABLES = ["factor", "stage", "saleable"]
DATE_LABELS = {
    "factor": "Subcultured from",
    "stage": "Entered the stage from",
    "saleable": "Line started from",
}
EMPTY = {
    "factor": "No subcultures between these dates.",
    "stage": "No batches entered a stage between these dates.",
    "saleable": "No lines started between these dates.",
}
COUNTED = {
    "factor": ["same count unit", "Germinations", "imported from V.2"],
    "stage": ["an existing batch", "still open", "imported from V.2"],
    "saleable": ["already saleable", "imported from V.2"],
}


@pytest.fixture
def plant(user: int) -> int:
    return plant_in("portfolio", user, sku="PHL004")


@pytest.fixture
def reader(read_only: User) -> Client:
    return client_of(read_only)


def one_of_each(tech: User, plant: int) -> int:
    """A parent with a session, so every table has a line; its id."""
    top = jars(tech, plant)
    subcultured(tech, top)
    return top


def lines_with_blanks(page: Response) -> list[str]:
    """As `lines`, keeping the empty values (`unit=`, `from=`)."""
    found = (urlsplit(html.unescape(each)) for each in links(page))
    return sorted(f"{each.path}?{each.query}" for each in found if each.path == BATCHES)


def query_of(address: str) -> dict[str, str]:
    return dict(parse_qsl(urlsplit(address).query, keep_blank_values=True))


def first_list(client: Client, by: str, **query: str) -> str:
    return lines_with_blanks(client.get(METRICS, {"by": by, **query}))[0]


# ------------------------------------------------------------- the tables


def test_ac13_a_factor_with_its_cycle(reader: Client, tech: User, plant: int) -> None:
    parent = jars(tech, plant, days=21)
    for _ in range(5):
        subcultured(tech, parent, used=8, children=6, per_child=11)

    page = reader.get(METRICS, {"by": "factor"})

    assert page.status_code == 200
    assert "PHL004" in words(page)
    assert "8.3 · typical cycle 21 days" in words(page)


def test_ac17_below_5_sessions_only_the_count(
    reader: Client, tech: User, plant: int
) -> None:
    parent = jars(tech, plant)
    for _ in range(2):
        subcultured(tech, parent)

    page = reader.get(METRICS, {"by": "factor"})

    assert "Not enough sessions yet (2 of 5)" in words(page)
    assert "typical cycle" not in words(page).split("How this is counted")[0]
    assert len(lines(page)) == 1  # AC7: linked all the same


def test_f5_how_many_sessions_the_cycle_comes_from(
    reader: Client, tech: User, plant: int
) -> None:
    dated, undated = jars(tech, plant), jars(tech, plant, stage_code="P4",
                                             media_code=None)  # fmt: skip
    for _ in range(5):
        subcultured(tech, dated)
    subcultured(tech, undated)

    assert "cycle from 5 of 6" in words(reader.get(METRICS, {"by": "factor"}))


def test_ac15_conversion_and_days_in_a_stage(
    reader: Client, tech: User, plant: int
) -> None:
    batches = [started_on(tech, plant, 31) for _ in range(7)]
    for batch in batches[:5]:
        moved(tech, batch, "A1")

    page_words = words(reader.get(METRICS, {"by": "stage"}))

    assert "P2" in page_words
    assert "71.4 % (5 of 7)" in page_words
    assert "2 still open" in page_words
    assert "7 batches, 2 still running, 0 ended" in page_words
    assert "31 days (5 stays)" in page_words
    assert "Not enough stays yet (0 of 5)" in page_words  # the A1 line


def test_ac16_weeks_to_saleable(reader: Client, tech: User, plant: int) -> None:
    batches = [started_on(tech, plant, 70) for _ in range(6)]
    for batch in batches[:5]:
        moved(tech, batch, "P4")

    page_words = words(reader.get(METRICS, {"by": "saleable"}))

    assert "6 lines, 1 not there yet, 0 ended" in page_words
    assert "10.0 weeks" in page_words


def test_ac17_below_5_lines(reader: Client, tech: User, plant: int) -> None:
    started(tech, plant)

    page = reader.get(METRICS, {"by": "saleable"})

    assert "Not enough lines yet (0 of 5)" in words(page)
    assert len(lines(page)) == 1


@pytest.mark.parametrize(("by", "unit"), zip(TABLES, ["plant", "", ""], strict=True))
def test_each_line_links_with_its_key_and_unit(
    reader: Client, tech: User, plant: int, by: str, unit: str
) -> None:
    one_of_each(tech, plant)
    key = "P2" if by == "stage" else str(plant)

    page = reader.get(METRICS, {"by": by, "from": "", "to": ""})

    wanted = {"by": by, "key": key, "unit": unit, "from": "", "to": ""}
    assert wanted in [query_of(each) for each in lines_with_blanks(page)]


@pytest.mark.parametrize("by", TABLES)
def test_an_empty_range_says_so(reader: Client, by: str) -> None:
    assert EMPTY[by] in words(reader.get(METRICS, {"by": by}))


@pytest.mark.parametrize("by", TABLES)
def test_the_date_fields_are_labelled_for_the_table(reader: Client, by: str) -> None:
    assert DATE_LABELS[by] in words(reader.get(METRICS, {"by": by}))


@pytest.mark.parametrize("by", TABLES)
def test_the_table_s_own_link_is_marked_current(reader: Client, by: str) -> None:
    page = reader.get(METRICS, {"by": by})
    current = [
        tag
        for tag in re.findall(r"<a\b[^>]*>", text(page))
        if 'aria-current="page"' in tag and "by=" in tag
    ]

    assert len(current) == 1
    assert f"by={by}" in current[0]


@pytest.mark.parametrize("by", TABLES)
def test_how_this_is_counted_is_said_in_words(reader: Client, by: str) -> None:
    page_words = words(reader.get(METRICS, {"by": by}))

    assert "How this is counted" in page_words
    for phrase in COUNTED[by]:
        assert phrase in page_words


def test_every_table_is_linked_from_the_first(reader: Client) -> None:
    found = {query.get("by") for query in queries_of(reader.get(METRICS), METRICS)}

    assert set(TABLES) <= found


# ---------------------------------------------------------------- the dates


def test_f6_multiplication_opens_on_12_weeks(reader: Client) -> None:
    page = reader.get(METRICS, {"by": "factor"})

    assert field_value(page, "from") == twelve_weeks_start().isoformat()
    assert field_value(page, "to") == ago(0).isoformat()


@pytest.mark.parametrize("by", ["stage", "saleable"])
def test_f15_stages_and_saleable_open_on_all_dates(
    reader: Client, tech: User, plant: int, by: str
) -> None:
    old = started_on(tech, plant, 400)

    page = reader.get(METRICS, {"by": by})

    assert (field_value(page, "from"), field_value(page, "to")) == ("", "")
    assert f"/batches/{old}/" in links(reader.get(lines_with_blanks(page)[0]))


@pytest.mark.parametrize("by", ["plant", "factor", "stage", "saleable"])
@pytest.mark.parametrize(
    "chosen", [{}, {"from": "2026-01-01", "to": ""}], ids=["opened", "chosen"]
)
def test_back_from_a_list_carries_only_chosen_dates(
    reader: Client, tech: User, plant: int, by: str, chosen: dict[str, str]
) -> None:
    top = jars(tech, plant)
    [child] = subcultured(tech, top)
    moved(tech, child, "P4")

    page = reader.get(first_list(reader, by, **chosen))

    [back] = [
        each
        for each in (html.unescape(link) for link in links(page))
        if each.startswith(f"{METRICS}?")
    ]
    assert query_of(back) == {"by": by, **chosen}


@pytest.mark.parametrize("by", ["plant", "factor", "stage"])
def test_table_links_carry_only_chosen_dates(reader: Client, by: str) -> None:
    chosen = {"from": "2026-11-18", "to": "2026-11-19"}
    unpicked, picked = (
        reader.get(METRICS, {"by": by}),
        reader.get(METRICS, {"by": by, **chosen}),
    )
    assert (unpicked.status_code, picked.status_code) == (200, 200)

    plain = [query for query in queries_of(unpicked, METRICS) if query]
    dated = [query for query in queries_of(picked, METRICS) if query]

    assert plain and all(set(query) == {"by"} for query in plain)
    assert dated and all(query.items() >= chosen.items() for query in dated)


@pytest.mark.parametrize("by", TABLES)
@pytest.mark.parametrize(
    ("query", "message"),
    [
        ({"from": "abc"}, BAD_DATE),
        ({"from": "2026-11-20", "to": "2026-11-19"}, BACKWARDS),
    ],
)
def test_bad_dates_say_so_and_show_no_figures(
    reader: Client, tech: User, plant: int, by: str, query: dict[str, str],
    message: str,
) -> None:  # fmt: skip
    one_of_each(tech, plant)

    page = reader.get(METRICS, {"by": by, **query})

    assert page.status_code == 200
    assert message in words(page)
    assert lines(page) == []


# ------------------------------------------------------------- the lists


def test_ac7_the_sessions_behind_a_factor(
    reader: Client, tech: User, plant: int
) -> None:
    parent = jars(tech, plant, days=28)
    subcultured(tech, parent, used=5, children=5, per_child=11)

    page = reader.get(first_list(reader, "factor"))

    assert f"/batches/{parent}/" in links(page)
    assert "28" in words(page)
    assert "Total 5 55" in words(page)


def test_ac7_the_stays_behind_a_stage(reader: Client, tech: User, plant: int) -> None:
    running = started(tech, plant)

    page = reader.get(batches_url(by="stage", key="P2", unit=""))

    assert f"/batches/{running}/" in links(page)
    assert "still running" in words(page)


def test_ac7_the_lines_behind_a_saleable_figure(
    reader: Client, tech: User, plant: int
) -> None:
    top = jars(tech, plant, days=14)
    [child] = subcultured(tech, top, per_child=10)
    moved(tech, child, "P4")

    page = reader.get(batches_url(by="saleable", key=plant, unit=""))

    assert {f"/batches/{top}/", f"/batches/{child}/"} <= links(page)
    assert "2.0" in words(page)


@pytest.mark.parametrize(("by", "unit"), zip(TABLES, ["plant", "", ""], strict=True))
def test_ac7_a_list_past_50_rows(
    reader: Client, tech: User, plant: int, by: str, unit: str
) -> None:
    if by == "factor":
        parent = jars(tech, plant)
        for _ in range(51):
            subcultured(tech, parent)
    else:
        for _ in range(51):
            started(tech, plant)
    address = batches_url(by=by, key="P2" if by == "stage" else plant, unit=unit)

    first, second = reader.get(address), reader.get(f"{address}&page=2")

    def rows(page) -> int:  # type: ignore[no-untyped-def]
        return len(
            re.findall(r"<tr\b", text(page).split("<tbody")[1].split("</tbody")[0])
        )

    assert (rows(first), rows(second)) == (50, 1)


# --------------------------------------------------------- the query string


@pytest.mark.parametrize(
    "address",
    [
        f"{BATCHES}?by=factor&unit=vessel",
        f"{BATCHES}?by=factor&key=999999&unit=vessel",
        f"{BATCHES}?by=factor&key=abc&unit=vessel",
        f"{BATCHES}?by=stage&key=P2&unit=vessel",
        f"{BATCHES}?by=stage&key=ZZ&unit=",
        f"{BATCHES}?by=saleable&key={'9' * 40}&unit=",
        f"{BATCHES}?by=stage&key=P2&unit=&from=abc",
    ],
)
def test_a_bad_query_is_the_404_page(
    reader: Client, tech: User, plant: int, address: str
) -> None:
    one_of_each(tech, plant)

    assert reader.get(address).status_code == 404


# --------------------------------------------------------------- every page


@pytest.mark.parametrize("by", TABLES)
def test_every_role_sees_each_table_and_no_role_none(
    admin: User, tech: User, no_role: User, by: str
) -> None:
    for who in (admin, tech):
        assert client_of(who).get(METRICS, {"by": by}).status_code == 200
    refused = client_of(no_role).get(METRICS, {"by": by})
    assert refused.status_code == 403
    assert DENIED in words(refused)


@pytest.mark.parametrize("by", TABLES)
def test_the_pages_are_get_only_never_cached_and_have_no_inline_script(
    reader: Client, tech: User, plant: int, by: str
) -> None:
    one_of_each(tech, plant)

    for address in (f"{METRICS}?by={by}", first_list(reader, by)):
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
def test_300_batches_read_no_more_than_5(
    reader: Client, tech: User, plant: int, by: str
) -> None:
    top = jars(tech, plant)
    [child] = subcultured(tech, top, per_child=10, stage_code="P1")
    subcultured(tech, child)
    for _ in range(2):
        started(tech, plant)
    once = reads(reader, f"{METRICS}?by={by}")
    for _ in range(295):
        started(tech, plant)

    assert reads(reader, f"{METRICS}?by={by}") == once
