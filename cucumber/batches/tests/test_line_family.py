"""U2.1 F3, §4.1, "Other" (design §10): `read_family` and the two event reads
take a plant, a line or a list of batches, and without them read as before.

The first test passes today and must keep passing: callers that pass nothing
are unchanged. The rest are red until G3.
"""

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.test.utils import CaptureQueriesContext

from cucumber.batches.growth import Family, read_family
from cucumber.batches.tests.growth_measured import jars
from cucumber.batches.tests.line_stock import Stock, built_line
from cucumber.events.totals import first_intakes, stage_events
from cucumber.plants.tests.conftest import plant_in

pytestmark = pytest.mark.django_db


@pytest.fixture
def plant(user: int) -> int:
    return plant_in("portfolio", user, sku="PHL004")


@pytest.fixture
def stock(tech: User, plant: int) -> Stock:
    return built_line(tech, plant)


@pytest.fixture
def elsewhere(tech: User, user: int) -> int:
    """A batch of another plant, which no line of PHL004 may show."""
    return jars(
        tech,
        plant_in("portfolio", user, sku="PHL005", full_name="Another plant"),
        days=4,
    )


def only(family: Family, keep: set[int]) -> Family:
    """What `family` holds for `keep` alone."""
    return Family(
        {k: v for k, v in family.nodes.items() if k in keep},
        {k: v for k, v in family.children.items() if k in keep},
        {k: v for k, v in family.events.items() if k in keep},
        {k: v for k, v in family.intakes.items() if k in keep},
        family.imported & keep,
    )


def test_no_arguments_reads_everything_as_before(stock: Stock, elsewhere: int) -> None:
    family = read_family()

    assert {stock.top, stock.other_top, elsewhere} <= set(family.nodes)
    assert set(family.events) <= set(family.nodes)


def test_f3_a_plant_keeps_only_its_batches(stock: Stock, elsewhere: int) -> None:
    whole = read_family()
    kept = {stock.other_top} | stock.batches

    family = read_family(plant_id=stock.plant)

    assert set(family.nodes) == kept
    assert family == only(whole, kept)


def test_f3_a_line_keeps_its_top_and_what_descends_from_it(
    stock: Stock, elsewhere: int
) -> None:
    whole = read_family()

    family = read_family(plant_id=stock.plant, top_id=stock.top)

    assert family == only(whole, stock.batches)
    assert stock.other_top not in family.nodes


def test_f3_a_line_reads_four_queries_whatever_its_size(
    stock: Stock, tech: User, plant: int
) -> None:
    def reads(top: int) -> int:
        with CaptureQueriesContext(connection) as captured:
            read_family(plant_id=plant, top_id=top)
        return len(captured.captured_queries)

    assert reads(stock.top) == reads(stock.other_top) == 4


def test_f3_the_event_reads_keep_the_batches_asked_for(stock: Stock) -> None:
    kept = [stock.top, stock.first_child]

    assert stage_events(kept) == {k: v for k, v in stage_events().items() if k in kept}
    assert first_intakes(kept) == {
        k: v for k, v in first_intakes().items() if k in kept
    }


def test_f3_an_empty_list_reads_nothing_not_everything(stock: Stock) -> None:
    assert (stage_events([]), first_intakes([])) == ({}, {})
