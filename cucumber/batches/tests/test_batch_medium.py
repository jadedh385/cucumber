"""The batch page names the batch's medium and links to its recipe.

A batch holds no medium column: it is the one on the latest entry that brought
units in with a medium (a start, a subculture child, a transfer). A split or
quarantine batch with none of its own is on its parent's.
"""

import uuid

import pytest
from django.contrib.auth.models import User

from cucumber.batches.tests.conftest import started
from cucumber.batches.tests.test_batch_pages import batch_page, client_of, links, words
from cucumber.core.tests.stock import intake_into_new_batch
from cucumber.events.moves import transfer
from cucumber.events.services import split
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
from cucumber.plants.tests.conftest import plant_in
from cucumber.references.lists import ListName
from cucumber.references.services import add_item

pytestmark = pytest.mark.django_db

NO_MEDIUM = "No medium assigned."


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

    text, hrefs = shown(tech, batch)

    assert "Medium: M009 · Banana mix" in text
    assert "/media/M009/" in hrefs
    assert NO_MEDIUM not in text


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

    text, hrefs = shown(tech, batch)

    assert NO_MEDIUM in text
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

    text, hrefs = shown(tech, child)

    assert "Medium: M009 · Banana mix" in text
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
