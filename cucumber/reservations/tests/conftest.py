"""Fixtures for the U5.7 tests; the helpers are in `support.py`."""

import pytest
from django.contrib.auth.models import User

from cucumber.batches.tests.available_stock import plants_at, portfolio
from cucumber.reservations.tests.support import switch


@pytest.fixture
def reservations_on(db: None) -> None:
    switch(on=True)


@pytest.fixture
def held(user: int) -> int:
    """A Portfolio plant, PHL004, with the default minimum of 1."""
    return portfolio(user)


@pytest.fixture
def stock(tech: User, held: int) -> int:
    """PHL004 · B001: 12 plants in the Nursery at P4, all counted."""
    return plants_at(tech, held, 12)
