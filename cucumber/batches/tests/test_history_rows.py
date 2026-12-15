"""U2.1 §4.2, §13 (design): `history_rows` is `batch_history` split in two, and
the batch page's words do not change.

The first test passes today and is the pin: it holds the batch history's text
before the split. The second is red until G3.
"""

import pytest
from django.contrib.auth.models import User

from cucumber.batches.models import Batch
from cucumber.batches.pages import (
    batch_history,
    history_rows,
    transfer_sides,
)
from cucumber.batches.tests.conftest import VOID_REASON
from cucumber.batches.tests.line_stock import Stock, built_line, contaminate
from cucumber.events.models import Event
from cucumber.events.projection import count_differences
from cucumber.events.services import correct, void
from cucumber.plants.tests.conftest import plant_in

pytestmark = pytest.mark.django_db


@pytest.fixture
def stock(tech: User, user: int) -> Stock:
    return built_line(tech, plant_in("portfolio", user, sku="PHL004"))


def worked_on(tech: User, supervisor: User, stock: Stock) -> Batch:
    """The first child, with a voided Contamination and a corrected quantity."""
    voided = contaminate(tech, stock.first_child, 1, note="mistake")
    void(supervisor, voided, VOID_REASON)
    kept = contaminate(tech, stock.first_child, 2, note="fungus")
    correct(supervisor, kept, "correction_wrong_quantity", qty_out=1)
    return Batch.objects.get(pk=stock.first_child)


def test_pin_the_batch_history_text_before_the_split(
    tech: User, supervisor: User, stock: Stock
) -> None:
    batch = worked_on(tech, supervisor, stock)

    rows = batch_history(batch, Batch.objects.get(pk=stock.top)).rows

    assert [row.cells[2:] for row in rows] == [
        ("Correction", "−1 vessel", "Wrong quantity", "supervisor_1"),
        ("Contamination", "−2 vessels", "Fungal · fungus", "tech_1"),
        ("Void", "—", "Wrong batch", "supervisor_1"),
        ("Contamination (voided)", "−1 vessel", "Fungal · mistake", "tech_1"),
        ("Transfer", "−1 vessel", "to PHL004 · B006 (Nursery)", "tech_1"),
        ("Split", "−1 vessel", "shelf", "tech_1"),
        ("Stage Change", "—", "A1", "tech_1"),
        ("Stage Change", "—", "P2", "tech_1"),
        ("Intake", "+5 vessels", "Subculture of PHL004 · B001 · M001", "tech_1"),
    ]


def test_history_rows_gives_the_rows_batch_history_gives(
    tech: User, supervisor: User, stock: Stock
) -> None:
    batch = worked_on(tech, supervisor, stock)
    parent = Batch.objects.get(pk=stock.top)
    events = list(
        Event.objects.filter(batch_id=batch.pk)
        .select_related("staff", "recorded_by", "reason", "sale_channel")
        .order_by("-occurred_at", "-id")
    )
    voided = set(
        Event.objects.filter(batch_id=batch.pk, voids_event__isnull=False).values_list(
            "voids_event_id", flat=True
        )
    )

    rows = history_rows(
        events,
        {batch.pk: batch, parent.pk: parent},
        voided,
        count_differences(Event.objects.effective_events(batch.pk)),
        transfer_sides(batch, events),
    )

    assert rows == batch_history(batch, parent).rows
