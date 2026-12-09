"""The batch page and the plant page name each batch's medium.

The batch page links the code to its recipe; the plant's batch table shows the
code alone.

A batch holds no medium column: it is the one on the latest entry that brought
units in with a medium (a start, a subculture child, a transfer). A split or
quarantine batch with none of its own is on its parent's.
"""

import re
import uuid

import pytest
from django.contrib.auth.models import User
from pytest_django import DjangoAssertNumQueries

from cucumber.accounts.tests.helpers import text
from cucumber.batches.pages import plant_batches
from cucumber.batches.tests.conftest import started
from cucumber.batches.tests.test_batch_pages import (
    batch_page,
    client_of,
    links,
    words,
)
from cucumber.core.tests.rows import as_system, update
from cucumber.core.tests.stock import intake_into_new_batch
from cucumber.events.moves import transfer
from cucumber.events.services import close, split
from cucumber.events.subculture import quarantine, subculture_session
from cucumber.events.tests.test_move_services import a_move
from cucumber.events.tests.test_subculture_services import a_session, children_of
from cucumber.media.tests.support import (
    G_L,
    add_stock_items,
    first_version,
    line,
    recipe,
)
from cucumber.plants.models import Plant
from cucumber.plants.tests.conftest import plant_in
from cucumber.references.lists import ListName
from cucumber.references.services import add_item
from cucumber.references.tests.support import ARCHIVE_REASON

pytestmark = pytest.mark.django_db

NO_MEDIUM = "Medium —"


@pytest.fixture
def plant(user: int) -> int:
    return plant_in("portfolio", user, sku="PHL004")


@pytest.fixture
def banana(tech: User) -> str:
    """A medium whose label differs from its code."""
    return add_item(tech, ListName.MEDIA_CODES, "M009", "Banana mix").code


def shown(who: User, batch: int) -> tuple[str, set[str]]:
    response = client_of(who).get(batch_page(batch))
    return words(response), links(response)


def test_a_batch_shows_the_name_of_its_medium(
    tech: User, plant: int, banana: str
) -> None:
    batch = started(tech, plant, media_code=banana)

    page_words, hrefs = shown(tech, batch)

    assert "Stage P2 · Growth Medium M009 · Banana mix" in page_words
    assert "/media/M009/" in hrefs
    assert NO_MEDIUM not in page_words


def test_only_the_code_is_the_link(tech: User, plant: int, banana: str) -> None:
    batch = started(tech, plant, media_code=banana)

    body = text(client_of(tech).get(batch_page(batch)))

    assert re.search(r'<a [^>]*href="/media/M009/">M009</a> · Banana mix', body)


def test_a_label_equal_to_its_code_is_shown_once(tech: User, plant: int) -> None:
    code = add_item(tech, ListName.MEDIA_CODES, "M010", "M010").code
    batch = started(tech, plant, media_code=code)

    page_words, _ = shown(tech, batch)

    assert "Medium M010 Counts" in page_words


def test_a_switched_off_medium_says_so(tech: User, plant: int, banana: str) -> None:
    batch = started(tech, plant, media_code=banana)
    with as_system(ARCHIVE_REASON):
        update("media_codes", banana, {"active": False}, "code")

    page_words, hrefs = shown(tech, batch)

    assert "Medium M009 · Banana mix (switched off)" in page_words
    assert "/media/M009/" in hrefs


def test_the_medium_link_opens_that_medium_with_every_ingredient(
    tech: User, plant: int, banana: str
) -> None:
    add_stock_items()
    first_version(
        tech, banana, recipe(line("cmp_ba", "0.5"), line("cmp_sugar", "30", G_L))
    )
    first_version(tech, "M001", recipe(line("cmp_naa", "7")))
    batch = started(tech, plant, media_code=banana)
    _, hrefs = shown(tech, batch)
    [href] = [each for each in hrefs if each.startswith("/media/M")]

    opened = words(client_of(tech).get(href))

    assert "M009 · Banana mix" in opened
    assert "BA 0.5 mg/L" in opened
    assert "Sugar 30 g/L" in opened
    assert "NAA" not in opened


def test_a_batch_with_no_medium_says_so(tech: User, plant: int) -> None:
    batch = intake_into_new_batch(tech, plant, 5)  # Nursery: no medium

    page_words, hrefs = shown(tech, batch)

    assert NO_MEDIUM in page_words
    assert not [each for each in hrefs if each.startswith("/media/M")]


def test_a_subculture_leaves_the_parent_on_its_own_medium(
    tech: User, plant: int, banana: str
) -> None:
    parent = started(tech, plant, media_code=banana)
    subculture_session(uuid.uuid4(), tech, parent, a_session(media_code="M001"))
    child = children_of(parent)[0].pk

    assert "/media/M009/" in shown(tech, parent)[1]
    assert "/media/M001/" in shown(tech, child)[1]


def test_a_split_batch_is_on_its_parents_medium(
    tech: User, plant: int, banana: str
) -> None:
    parent = started(tech, plant, media_code=banana)
    [child] = split(uuid.uuid4(), tech, parent, 2, "for Kim").batch_ids

    page_words, hrefs = shown(tech, child)

    assert "Medium M009 · Banana mix" in page_words
    assert "/media/M009/" in hrefs


def test_a_split_of_a_quarantine_batch_goes_back_to_the_first_medium(
    tech: User, plant: int, banana: str
) -> None:
    parent = started(tech, plant, media_code=banana)
    [held] = quarantine(uuid.uuid4(), tech, parent, 4).batch_ids
    [grandchild] = split(uuid.uuid4(), tech, held, 1, "second look").batch_ids

    assert "/media/M009/" in shown(tech, held)[1]
    assert "/media/M009/" in shown(tech, grandchild)[1]


def test_units_kept_at_a_subculture_stay_on_the_parents_medium(
    tech: User, plant: int, banana: str
) -> None:
    parent = started(tech, plant, media_code=banana)
    session = a_session(media_code="M001", kept=1)
    subculture_session(uuid.uuid4(), tech, parent, session)
    [held] = children_of(parent, "quarantine")

    assert "/media/M009/" in shown(tech, held.pk)[1]


def test_a_transfer_to_the_nursery_does_not_take_the_medium_along(
    tech: User, plant: int, banana: str
) -> None:
    parent = started(tech, plant, media_code=banana)
    saved = transfer(uuid.uuid4(), tech, parent, a_move(qty=2))
    [moved] = saved.batch_ids

    assert NO_MEDIUM in shown(tech, moved)[0]


def medium_column(plant: int, *, open_only: bool = False) -> list[str]:
    """The plant table's Medium cells, in batch number order here."""
    table = plant_batches(Plant.objects.get(pk=plant), open_only=open_only)
    at = [str(column.label) for column in table.columns].index("Medium")
    assert at == 3  # Batch, Location, Stage, Medium
    return [row.cells[at] for row in sorted(table.rows, key=lambda row: row.cells[0])]


def test_the_plant_page_shows_each_batchs_medium_code(
    tech: User, plant: int, banana: str
) -> None:
    parent = started(tech, plant, media_code=banana)  # B001
    session = a_session(media_code="M001", children=1)  # B002
    subculture_session(uuid.uuid4(), tech, parent, session)
    split(uuid.uuid4(), tech, parent, 2, "for Kim")  # B003
    intake_into_new_batch(tech, plant, 5)  # B004: Nursery, no medium

    assert medium_column(plant) == ["M009", "M001", "M009", "—"]
    assert "Medium" in words(client_of(tech).get(f"/plants/{plant}/"))


def test_a_split_keeps_its_medium_when_the_closed_parent_is_hidden(
    tech: User, plant: int, banana: str
) -> None:
    parent = started(tech, plant, media_code=banana, qty=2)
    split(uuid.uuid4(), tech, parent, 2, "for Kim")
    close(uuid.uuid4(), tech, parent)

    assert medium_column(plant, open_only=True) == ["M009"]


def test_more_batches_take_no_more_queries(
    tech: User,
    plant: int,
    banana: str,
    django_assert_num_queries: DjangoAssertNumQueries,
) -> None:
    parent = started(tech, plant, media_code=banana)
    split(uuid.uuid4(), tech, parent, 1, "first")
    found = Plant.objects.select_related("genus").get(pk=plant)
    with django_assert_num_queries(4):  # batches, entries, parents, their entries
        plant_batches(found)
    split(uuid.uuid4(), tech, parent, 1, "second")
    split(uuid.uuid4(), tech, parent, 1, "third")

    with django_assert_num_queries(4):
        plant_batches(found)
