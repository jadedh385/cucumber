"""U5.11 AC10, design §3: `events 0004_subculture_no_units`, forward and back.

Forward loosens `event_subculture_shape` and changes no row. Its undo refuses,
naming the count, while any Subculture with 0 out exists, a voided one too:
its row stays, and the old rule would reject it.

Red until G3: each looks the migration up by name first, so it stops on
"Cannot find". They migrate the test database, so they commit.
"""

import pytest

from cucumber.core.tests.rows import fetch_all, make_event, refused_by, run
from cucumber.events.tests.test_sale_migrations import (
    a_batch,
    forward_again,
    is_applied,
    migrate,
    migration,
    says_count,
)

pytestmark = pytest.mark.usefixtures("forward_again")

__all__ = ["forward_again"]  # a fixture, used by name

EVENTS_0003 = "0003_sale"
EVENTS_0004 = "0004_subculture_no_units"


def cut(batch: int, maker: int) -> int:
    return make_event(batch, maker, "subculture", qty_out=0, media_code="M001")


def stored() -> list[tuple[object, ...]]:
    return fetch_all("SELECT * FROM events ORDER BY id")


def test_ac10_forward_changes_no_stored_row_and_then_lets_0_in() -> None:
    migration("events", EVENTS_0004)
    migrate("events", EVENTS_0003)
    batch, maker = a_batch()
    make_event(batch, maker, "subculture", qty_out=2, media_code="M001")
    before = stored()

    migrate("events", EVENTS_0004)

    assert stored() == before
    cut(batch, maker)


def test_s3_undo_and_redo_with_no_cuttings() -> None:
    migration("events", EVENTS_0004)
    batch, maker = a_batch()
    make_event(batch, maker, "subculture", qty_out=2, media_code="M001")
    run("SET CONSTRAINTS ALL IMMEDIATE")

    migrate("events", EVENTS_0003)
    with refused_by("event_subculture_shape"):  # the old rule is back
        cut(batch, maker)

    migrate("events", EVENTS_0004)
    cut(batch, maker)


@pytest.mark.parametrize("is_voided", [False, True], ids=["live", "voided"])
def test_s3_undo_refuses_while_cuttings_exist(is_voided: bool) -> None:
    migration("events", EVENTS_0004)
    batch, maker = a_batch()
    first = cut(batch, maker)
    if is_voided:
        make_event(batch, maker, "void", "void", voids_event_id=first)
    else:
        cut(batch, maker)

    with pytest.raises(RuntimeError) as caught:
        migrate("events", EVENTS_0003)

    assert says_count(caught.value, 1 if is_voided else 2), caught.value
    assert is_applied("events", EVENTS_0004)
    cut(batch, maker)  # the new rule still stands
