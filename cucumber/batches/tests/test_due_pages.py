"""U2.2 AC12–AC15, AC19, design §5: the due list and its home tile.

The page is asked on the real clock: a batch started now is due after
its stage's days, so these tests move the clock with `time_machine`.
"""

from datetime import timedelta

import pytest
import time_machine
from django.contrib.auth.models import User
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext

from cucumber.accounts.tests.helpers import text
from cucumber.batches.tests.conftest import started
from cucumber.batches.tests.test_batch_pages import links, words
from cucumber.batches.tests.test_due_rows import DAYS, set_days
from cucumber.core.dates import bangkok_today
from cucumber.core.tests.stock import make_staff
from cucumber.plants.tests.conftest import plant_in

pytestmark = pytest.mark.django_db

DUE = "/batches/due/"
HOME = "/"
EMPTY = "No Lab batch is due for a subculture."
NO_DAYS = "No stage has days between subcultures set yet. The Owner sets them in Lists."


def signed_in(who: User) -> Client:
    client = Client()
    client.force_login(who)
    return client


def after(days: int) -> time_machine.travel:
    return time_machine.travel(
        bangkok_today() + timedelta(days=days), tick=False
    )  # midnight UTC, 07:00 in Bangkok: the same Bangkok day


@pytest.fixture
def plant(user: int) -> int:
    return plant_in("portfolio", user, sku="PHL004")


@pytest.fixture(autouse=True)
def p2_days() -> None:
    set_days("P2", DAYS)


# --------------------------------------------------------- the list page
def test_the_page_says_when_nothing_is_due(tech: User, plant: int) -> None:
    started(tech, plant)

    page = words(signed_in(tech).get(DUE))

    assert EMPTY in page
    assert "Subculture due · Lab" in page


def test_the_page_says_when_no_stage_has_days(tech: User, plant: int) -> None:
    set_days("P2", None)

    assert NO_DAYS in words(signed_in(tech).get(DUE))


def test_a_due_batch_is_a_row_with_its_words_and_a_link(tech: User, plant: int) -> None:
    batch = started(tech, plant)

    with after(DAYS):
        response = signed_in(tech).get(DUE)
    page = words(response)

    assert "PHL004 · B001 (Pink Princess)" in page
    assert "12 vessels" in page
    assert "Started" in page
    assert "Due today" in page
    assert "1 due today" in page
    assert f"/batches/{batch}/" in links(response)


def test_an_overdue_batch_says_how_late_and_the_head_counts_batches(
    tech: User, plant: int
) -> None:
    started(tech, plant)
    started(tech, plant, count_unit="plant", plants_per_vessel=None, qty=40)

    with after(DAYS + 3):
        page = words(signed_in(tech).get(DUE))

    assert "Overdue by 3 days" in page
    assert "2 overdue" in page  # batches, not 52 units
    assert "12 vessels" in page
    assert "40 plants" in page


def test_one_day_late_is_singular(tech: User, plant: int) -> None:
    started(tech, plant)

    with after(DAYS + 1):
        assert "Overdue by 1 day" in words(signed_in(tech).get(DUE))


def test_read_only_may_open_the_page(read_only: User, plant: int) -> None:
    assert signed_in(read_only).get(DUE).status_code == 200


def test_a_signed_out_visitor_is_sent_to_log_in() -> None:
    assert Client().get(DUE).status_code == 302


def test_the_page_is_never_cached(tech: User) -> None:
    assert "no-store" in signed_in(tech).get(DUE)["Cache-Control"]


def test_only_get_is_allowed(tech: User) -> None:
    assert signed_in(tech).post(DUE).status_code == 405


# ----------------------------------------------------------- the home tile
def test_a_tech_sees_none_overdue_when_nothing_is_late(tech: User, plant: int) -> None:
    started(tech, plant)

    response = signed_in(tech).get(HOME)

    assert "Subculture due · none overdue" in words(response)
    assert DUE in links(response)


def test_the_tile_counts_the_batches_overdue(tech: User, plant: int) -> None:
    started(tech, plant)
    started(tech, plant)

    with after(DAYS + 1):
        assert "Subculture due · 2 overdue" in words(signed_in(tech).get(HOME))


def test_a_batch_due_today_is_not_yet_overdue_on_the_tile(
    tech: User, plant: int
) -> None:
    started(tech, plant)

    with after(DAYS):
        assert "Subculture due · none overdue" in words(signed_in(tech).get(HOME))


@pytest.mark.parametrize("role", ["supervisor", "admin"])
def test_supervisor_and_admin_see_the_tile(role: str) -> None:
    who = make_staff(f"{role}_x", role)

    assert "Subculture due" in words(signed_in(who).get(HOME))


def test_read_only_and_no_role_see_no_tile_and_no_reader_runs(
    read_only: User, no_role: User, plant: int
) -> None:
    for who in (read_only, no_role):
        with CaptureQueriesContext(connection) as queries:
            html = text(signed_in(who).get(HOME))
        assert "Subculture due" not in html
        assert not [q for q in queries if "default_subculture_days" in q["sql"]]
