"""U3.4b AC14–AC18, design F6–F8, §5, §5.2: the results page and the batches
behind each figure.

Page names (design §13): `medium_results` (`/media/<code>/results/?stage=`)
and `medium_results_batches` (`…/results/batches/?v=&unit=&stage=`).

Red until G3: no results pages (404) and `batches_counted` is a stub.
"""

import html
import re
import uuid

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext

from cucumber.accounts.tests.helpers import Response, text

# U5.8a: vessels count as plants in reports; with no number, one plant each.
from cucumber.batches.tests.conftest import started_unnumbered as started
from cucumber.batches.tests.test_batch_pages import client_of, links, words
from cucumber.core.tests.stock import days_ago, log
from cucumber.events.moves import transfer
from cucumber.events.services import close, split
from cucumber.events.tests.test_move_services import a_move
from cucumber.media.tests.support import add_stock_items, dated_version, days_back
from cucumber.plants.tests.conftest import plant_in

pytestmark = pytest.mark.django_db

CODE = "M003"
RESULTS = f"/media/{CODE}/results/"
BATCHES = f"/media/{CODE}/results/batches/"
FUNGAL = "contamination_fungal"


@pytest.fixture(autouse=True)
def stock_items(db: None) -> None:
    add_stock_items()


@pytest.fixture
def plant(user: int) -> int:
    return plant_in("portfolio", user, sku="PHL004")


@pytest.fixture
def reader(read_only: User) -> Client:
    return client_of(read_only)


def on_code(by: User, plant: int, **overrides: object) -> int:
    return started(by, plant, **({"media_code": CODE} | overrides))


def hrefs(response: Response) -> set[str]:
    return {html.unescape(each) for each in links(response)}


def figure_link(version: str, unit: str = "plant", stage: str | None = None) -> str:
    stage_part = f"&stage={stage}" if stage else ""
    return f"{BATCHES}?v={version}&unit={unit}{stage_part}"


# ------------------------------------------------------------- the table


def test_ac14_a_figure_by_version_and_unit(
    reader: Client, tech: User, plant: int
) -> None:
    """Five batches of 12 vessels on version 2, 3 vessels thrown away, three
    batches moved to the Nursery and closed: two still open (F6)."""
    dated_version(tech.pk, 1, days_back(10))
    dated_version(tech.pk, 2, days_back(0))
    batches = [on_code(tech, plant) for _ in range(5)]
    log(tech, batches[0], "contamination", qty_out=2, reason_code=FUNGAL)
    log(tech, batches[1], "contamination", qty_out=1, reason_code=FUNGAL)
    close_after_emptying(tech, batches[2:])

    page = reader.get(RESULTS)

    assert page.status_code == 200
    page_words = words(page)
    assert "Version 2" in page_words
    assert "5 batches, 2 still open" in page_words
    assert "5.0 % (3 of 60)" in page_words
    assert figure_link("2") in hrefs(page)


def close_after_emptying(by: User, batches: list[int]) -> None:
    """Each batch's 12 vessels moved to a new Nursery batch (not followed, F4),
    then the batch closed: no contamination, nothing open on the medium."""
    for batch in batches:
        transfer(uuid.uuid4(), by, batch, a_move(qty=12))
        close(uuid.uuid4(), by, batch)


def test_ac15_below_the_minimum_only_the_count(
    reader: Client, tech: User, plant: int
) -> None:
    dated_version(tech.pk, 1, days_back(0))
    for _ in range(3):
        on_code(tech, plant)

    page_words = words(reader.get(RESULTS))

    assert "Not enough batches yet (3 of 5)" in page_words
    assert " % (" not in page_words


def test_f7_batches_before_version_1_have_their_own_row(
    reader: Client, tech: User, plant: int
) -> None:
    on_code(tech, plant)  # no recipe yet

    page = reader.get(RESULTS)

    assert "Before version 1" in words(page)
    assert figure_link("none") in hrefs(page)


def test_ac17_every_figure_links_to_its_batches_even_below_the_minimum(
    reader: Client, tech: User, plant: int
) -> None:
    dated_version(tech.pk, 1, days_back(0))
    on_code(tech, plant)

    assert figure_link("1") in hrefs(reader.get(RESULTS))


def test_u5_8a_ac5_vessels_and_plants_share_one_figure(
    reader: Client, tech: User, plant: int
) -> None:
    """Q2 a: the medium results page merges as Metrics does."""
    dated_version(tech.pk, 1, days_back(0))
    on_code(tech, plant)
    on_code(tech, plant, count_unit="plant", container_type_code="jar",
            plants_per_vessel=None)  # fmt: skip

    found = hrefs(reader.get(RESULTS))

    assert figure_link("1", "plant") in found
    assert figure_link("1", "vessel") not in found


def test_ac18_no_multiplication_figure_only_a_note(
    reader: Client, tech: User, plant: int
) -> None:
    on_code(tech, plant)

    page = reader.get(RESULTS)
    page_words = words(page)

    assert "Multiplication by plant: Metrics" in page_words
    assert "/metrics/?by=factor" in links(page)
    assert "per unit used" not in page_words


def test_how_this_is_counted_is_said_in_words(reader: Client) -> None:
    page_words = words(reader.get(RESULTS))

    assert "How this is counted" in page_words
    assert "units thrown away or quarantined" in page_words
    assert "net increase found by stock counts" in page_words


def test_g4_a_version_with_no_batches_shows_0_of_5(
    reader: Client, tech: User, plant: int
) -> None:
    dated_version(tech.pk, 1, days_back(10))
    dated_version(tech.pk, 2, days_back(0))
    on_code(tech, plant)  # version 2

    page = reader.get(RESULTS)
    page_words = words(page)

    assert page_words.index("Version 2") < page_words.index("Version 1")
    assert "Not enough batches yet (0 of 5)" in page_words
    assert figure_link("1") not in hrefs(page)


def test_g4_a_saved_version_with_no_batches_at_all_shows_0_of_5(
    reader: Client, tech: User
) -> None:
    dated_version(tech.pk, 1, days_back(0))

    page_words = words(reader.get(RESULTS))

    assert "Not enough batches yet (0 of 5)" in page_words
    assert "No batches on this medium yet" not in page_words
    assert "Before version 1" not in page_words.split("How this is counted")[0]


@pytest.mark.parametrize("address", [f"{BATCHES}?v=none&unit=plant", f"/media/{CODE}/"])
def test_ac18_no_multiplication_figure_on_the_other_pages(
    reader: Client, tech: User, plant: int, address: str
) -> None:
    on_code(tech, plant)

    page_words = words(reader.get(address))

    assert "per unit used" not in page_words
    assert "ultiplication" not in page_words


def test_a_medium_with_no_batches_says_so(reader: Client) -> None:
    page = reader.get(RESULTS)

    assert page.status_code == 200
    assert "No batches on this medium yet" in words(page)


def test_the_medium_page_links_to_its_results(reader: Client) -> None:
    assert RESULTS in hrefs(reader.get(f"/media/{CODE}/"))


@pytest.mark.parametrize(
    "address",
    ["/media/M999/results/", "/media/M999/results/batches/?v=none&unit=plant"],
)
def test_an_unknown_medium_is_the_404_page(reader: Client, address: str) -> None:
    assert reader.get(address).status_code == 404


# ------------------------------------------------- F8: the stage filter


def test_f8_the_stage_filter_lists_only_stages_that_occur(
    reader: Client, tech: User, plant: int
) -> None:
    on_code(tech, plant, stage_code="P1")
    on_code(tech, plant, stage_code="P2")

    page = text(reader.get(RESULTS))
    select = re.search(r'<select[^>]*name="stage".*?</select>', page, re.S)

    assert select is not None
    assert re.findall(r'<option[^>]*value="([^"]*)"', select.group(0)) == [
        "",
        "P1",
        "P2",
    ]
    assert "All stages" in select.group(0)


def test_f8_a_stage_keeps_only_its_batches_and_its_links_carry_it(
    reader: Client, tech: User, plant: int
) -> None:
    on_code(tech, plant, stage_code="P1")
    on_code(tech, plant, stage_code="P2")
    on_code(tech, plant, stage_code="P2")

    page = reader.get(f"{RESULTS}?stage=P1")

    assert "Not enough batches yet (1 of 5)" in words(page)
    assert figure_link("none", stage="P1") in hrefs(page)


# ------------------------------------------------ AC17: the batch list


def test_ac17_the_batch_list_shows_each_batch_and_a_total_equal_to_the_figure(
    reader: Client, tech: User, plant: int
) -> None:
    dated_version(tech.pk, 1, days_back(0))
    batches = [on_code(tech, plant) for _ in range(5)]
    log(tech, batches[0], "contamination", qty_out=3, reason_code=FUNGAL)

    page = reader.get(f"{BATCHES}?v=1&unit=plant")

    assert page.status_code == 200
    assert {f"/batches/{batch}/" for batch in batches} <= hrefs(page)
    assert "Total 60 3" in words(page)
    assert "5.0 % (3 of 60)" in words(page)


def test_the_batch_list_shows_no_notes_and_no_names(
    reader: Client, tech: User, plant: int
) -> None:
    batch = on_code(tech, plant, note="Mali dropped this tray")

    page = reader.get(f"{BATCHES}?v=none&unit=plant")
    page_words = words(page)

    assert f"/batches/{batch}/" in hrefs(page)
    assert "Mali" not in page_words
    assert tech.email not in page_words


def test_the_batch_list_of_one_version_has_only_its_batches(
    reader: Client, tech: User, plant: int
) -> None:
    dated_version(tech.pk, 1, days_back(10))
    dated_version(tech.pk, 2, days_back(1))
    old = on_code(tech, plant)  # today: version 2
    older = on_code(tech, plant, occurred_at=days_ago(5, 10))  # version 1

    found = hrefs(reader.get(f"{BATCHES}?v=1&unit=plant"))

    assert f"/batches/{older}/" in found
    assert f"/batches/{old}/" not in found


def test_f8_the_batch_list_of_a_stage_totals_only_its_batches(
    reader: Client, tech: User, plant: int
) -> None:
    at_p1 = on_code(tech, plant, stage_code="P1")
    at_p2 = on_code(tech, plant, stage_code="P2")
    log(tech, at_p2, "contamination", qty_out=3, reason_code=FUNGAL)

    page = reader.get(f"{BATCHES}?v=none&unit=plant&stage=P1")
    found = hrefs(page)

    assert f"/batches/{at_p1}/" in found
    assert f"/batches/{at_p2}/" not in found
    assert "Total 12 0" in words(page)
    assert f"{RESULTS}?stage=P1" in found


# --------------------------------------- the query string (security, HIGH)


@pytest.mark.parametrize(
    "query",
    [
        "v=abc&unit=plant",
        "v=-1&unit=plant",
        f"v={'9' * 20}&unit=plant",
        "v=1.5&unit=plant",
        "unit=plant",
        "v=1",
        "v=1&unit=jar",
        "v=1&unit=plant&stage=ZZ",
        f"v=1&unit=plant&stage={'P' * 500}",
        "v=1&unit=vessel",  # an old link: P2 vessels are in plants now (U5.8a §5.1)
    ],
)
def test_a_bad_batch_list_query_is_the_404_page(
    reader: Client, tech: User, plant: int, query: str
) -> None:
    dated_version(tech.pk, 1, days_back(0))
    on_code(tech, plant)

    assert reader.get(f"{BATCHES}?{query}").status_code == 404


@pytest.mark.parametrize("stage", ["ZZ", "P" * 500, "'; DROP TABLE batches; --"])
def test_an_unknown_stage_is_the_404_page(reader: Client, stage: str) -> None:
    assert reader.get(RESULTS, {"stage": stage}).status_code == 404


def test_a_repeated_parameter_takes_its_last_value(
    reader: Client, tech: User, plant: int
) -> None:
    dated_version(tech.pk, 1, days_back(0))
    batch = on_code(tech, plant)

    page = reader.get(f"{BATCHES}?v=abc&v=1&unit=jar&unit=plant")

    assert page.status_code == 200
    assert f"/batches/{batch}/" in hrefs(page)


# --------------------------------------------------------------- every page


@pytest.mark.parametrize("address", [RESULTS, f"{BATCHES}?v=none&unit=plant"])
def test_the_results_pages_are_never_cached_and_have_no_inline_script(
    reader: Client, tech: User, plant: int, address: str
) -> None:
    on_code(tech, plant)

    response = reader.get(address)
    cache = response["Cache-Control"]

    assert "no-cache" in cache or "no-store" in cache or "max-age=0" in cache
    assert re.search(r"<script(?![^>]*\bsrc=)[^>]*>", text(response)) is None
    assert " style=" not in text(response)


def queries_for(client: Client, address: str) -> int:
    with CaptureQueriesContext(connection) as captured:
        assert client.get(address).status_code == 200
    return len(captured.captured_queries)


@pytest.mark.parametrize("address", [RESULTS, f"{BATCHES}?v=1&unit=plant"])
def test_the_results_pages_read_the_same_whatever_the_history(
    reader: Client, tech: User, plant: int, address: str
) -> None:
    dated_version(tech.pk, 1, days_back(0))
    on_code(tech, plant)
    once = queries_for(reader, address)
    for _ in range(6):
        log(tech, on_code(tech, plant), "contamination", qty_out=1, reason_code=FUNGAL)

    assert queries_for(reader, address) == once


@pytest.mark.parametrize("address", [RESULTS, f"{BATCHES}?v=1&unit=plant"])
def test_300_batches_read_no_more_than_one(
    reader: Client, tech: User, plant: int, address: str
) -> None:
    dated_version(tech.pk, 1, days_back(0))
    split(uuid.uuid4(), tech, on_code(tech, plant), 2, "one level")
    once = queries_for(reader, address)
    for _ in range(299):
        on_code(tech, plant)

    assert queries_for(reader, address) == once
