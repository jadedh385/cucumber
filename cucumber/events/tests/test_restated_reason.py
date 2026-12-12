"""A Correction's reason comes from what it changes, not from a pick."""

from datetime import UTC, datetime

import pytest

from cucumber.events.services import Restated

DAY = datetime(2026, 12, 3, tzinfo=UTC)


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        (Restated(qty_in=2), "correction_wrong_quantity"),
        (Restated(qty_out=2), "correction_wrong_quantity"),
        (Restated(counted_qty=2), "correction_wrong_quantity"),
        (Restated(media_code="M001"), "correction_wrong_media_code"),
        (Restated(stage_to="P1"), "correction_wrong_stage"),
        (Restated(occurred_at=DAY), "correction_wrong_date"),
        (Restated(qty_out=2, occurred_at=DAY), "correction_other"),
        (Restated(stage_to="P1", occurred_at=DAY), "correction_other"),
        (Restated(), "correction_other"),
    ],
)
def test_the_reason_names_the_one_thing_changed_else_other(
    changes: Restated, reason: str
) -> None:
    assert changes.reason_code == reason
