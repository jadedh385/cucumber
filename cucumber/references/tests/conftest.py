"""Set-up for the shared list tests (U3.4a G3).

A migration loads no media component or unit (AC6), but the shared list tests
switch, edit and add items on every list. So a non-committing test gets its
media rows here, inside its own transaction, which rolls back with the test.
A committing test starts from the flushed database and calls
`seed_media_lists` itself.
"""

from collections.abc import Iterator

import pytest

from cucumber.references.tests.support import seed_media_lists


@pytest.fixture(autouse=True)
def media_list_seeds(request: pytest.FixtureRequest) -> Iterator[None]:
    marker = request.node.get_closest_marker("django_db")
    if marker is None or marker.kwargs.get("transaction"):
        yield
        return
    request.getfixturevalue("db")
    seed_media_lists()
    yield
