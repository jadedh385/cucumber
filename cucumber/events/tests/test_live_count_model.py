"""U1.4a AC10, design §9: the live count is always the sum of the effective
events, whatever order they come in.

A seeded random walk of Count, Contamination, Out, Sale, Loss, Void and
Correction on one batch, some dated now and some backdated, checked after
every step against a model written here, independently of
`projection.project`: the batch's `live_count`, and `check_projections` finding
no difference. The model also
says beforehand whether the step must be refused, and by which rule ("Only N
left" at the entry's own date; `batch_count_not_negative` for a later point).

No `hypothesis` (not installed, design §9): `random.Random(seed)`, so a
failure names its seed and repeats.

Red until G3: `log_entry` is a stub.
"""

import random
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import pytest
from django.contrib.auth.models import User
from django.utils import timezone

from cucumber.core.refusals import Refused
from cucumber.core.tests.stock import batch_of, days_ago, intake_into_new_batch
from cucumber.events.entries import LogEntry, log_entry
from cucumber.events.management.commands.check_projections import differences
from cucumber.events.models import Event
from cucumber.events.services import correct, void

pytestmark = pytest.mark.django_db

STEPS = 30
SEEDS = [1, 2, 3, 4]
START = 10
NEEDS: dict[str, dict[str, Any]] = {
    "contamination": {"reason_code": "contamination_fungal"},
    "out": {"reason_code": "out_given_away"},
    "loss": {"reason_code": "loss_rot"},
    "sale": {"sale_channel": "shopify"},
}
CHOICES = ["count", *NEEDS]
STEP_KINDS = ["log", "log", "log", "void", "correct"]
CORRECTION_REASON = "correction_wrong_quantity"  # seeded (U0.2a)
LAST = float("inf")  # a new entry's id: after every saved one


@dataclass(frozen=True)
class Kept:
    """An effective event as the model sees it."""

    id: float
    at: datetime
    action: str
    qty: int


def totals(kept: list[Kept]) -> list[tuple[Kept, int, int]]:
    """Each event in (date, id) order with the total before and after it."""
    walked, total = [], 0
    for event in sorted(kept, key=lambda e: (e.at, e.id)):
        before = total
        total = event.qty if event.action == "count" else total + event.qty
        walked.append((event, before, total))
    return walked


def live(kept: list[Kept]) -> int:
    walked = totals(kept)
    return walked[-1][2] if walked else 0


def expected_refusal(kept: list[Kept], new: Kept | None = None) -> str | None:
    """The rule the services must refuse by, or None if the step must save."""
    for event, before, after in totals(kept):
        if event is new and new.action != "count" and -new.qty > before:
            return "log_more_than_left"
        if after < 0:
            return "batch_count_not_negative"
    return None


def a_date(rng: random.Random) -> datetime | None:
    """Now, or a backdated hour after the intake (6 days ago)."""
    if rng.random() < 0.5:
        return None
    return days_ago(rng.randint(1, 5), rng.randint(0, 23))


def try_a_log(rng: random.Random, tech: User, batch: int, kept: list[Kept]) -> None:
    action = rng.choice(CHOICES)
    qty = rng.randint(0, 15) if action == "count" else rng.randint(1, 6)
    at = a_date(rng)
    new = Kept(LAST, at or timezone.now(), action, qty if action == "count" else -qty)
    expected = expected_refusal([*kept, new], new)
    # Each sale is its own order: one order sells once from a batch (U5.7 F2).
    order = f"SO-{uuid.uuid4()}" if action == "sale" else None
    entry = LogEntry(
        action, qty, occurred_at=at, order_id=order, **NEEDS.get(action, {})
    )

    try:
        saved = log_entry(uuid.uuid4(), tech, batch, entry)
    except Refused as refusal:
        assert refusal.rule == expected, (action, qty, at, refusal)
        return
    assert expected is None, (action, qty, at, "saved, expected", expected)
    [event_id] = saved.event_ids
    stored = Event.objects.get(pk=event_id)
    kept.append(Kept(event_id, stored.occurred_at, action, new.qty))


def try_a_void(rng: random.Random, admin: User, kept: list[Kept]) -> None:
    logged = [event for event in kept if event.action != "intake"]
    if not logged:
        return
    target = rng.choice(logged)
    rest = [event for event in kept if event is not target]
    expected = expected_refusal(rest)

    try:
        void(admin, int(target.id), "void_wrong_batch")
    except Refused as refusal:
        assert refusal.rule == expected, (target, refusal)
        return
    assert expected is None, (target, "voided, expected", expected)
    kept.remove(target)


def try_a_correction(rng: random.Random, admin: User, kept: list[Kept]) -> None:
    """Restate one logged event's quantity; the model swaps it in place."""
    logged = [event for event in kept if event.action != "intake"]
    if not logged:
        return
    target = rng.choice(logged)
    is_count = target.action == "count"
    qty = rng.randint(0, 15) if is_count else rng.randint(1, 6)
    replaced = Kept(target.id, target.at, target.action, qty if is_count else -qty)
    rest = [replaced if event is target else event for event in kept]
    # U1.4b F10: restating the value it already has changes nothing.
    expected = "correction_no_change" if replaced == target else expected_refusal(rest)
    restated: dict[str, Any] = {"counted_qty": qty} if is_count else {"qty_out": qty}

    try:
        correct(admin, int(target.id), CORRECTION_REASON, **restated)
    except Refused as refusal:
        assert refusal.rule == expected, (target, qty, refusal)
        return
    assert expected is None, (target, qty, "corrected, expected", expected)
    kept[kept.index(target)] = replaced


@pytest.mark.parametrize("seed", SEEDS)
def test_ac10_the_live_count_is_the_sum_of_the_effective_events(
    tech: User, admin: User, plant: int, seed: int
) -> None:
    rng = random.Random(seed)  # noqa: S311 (a repeatable walk, not a secret)
    batch = intake_into_new_batch(tech, plant, START, occurred_at=days_ago(6, 1))
    intake = Event.objects.get(batch_id=batch)
    kept = [Kept(intake.pk, intake.occurred_at, "intake", START)]

    for step in range(STEPS):
        match rng.choice(STEP_KINDS):
            case "void":
                try_a_void(rng, admin, kept)
            case "correct":
                try_a_correction(rng, admin, kept)
            case _:
                try_a_log(rng, tech, batch, kept)

        assert batch_of(batch).live_count == live(kept), (seed, step, kept)
        assert differences(batch_of(batch)) == [], (seed, step)


def test_ac10_the_model_itself_judges_at_the_entry_s_date() -> None:
    """Self-check of the model: Intake 10, Count 2 later, an Out of 5 dated
    between them fits; an Out of 5 dated after the Count doesn't."""
    intake = Kept(1, days_ago(5, 9), "intake", 10)
    count = Kept(2, days_ago(1, 9), "count", 2)
    between = Kept(LAST, days_ago(3, 9), "out", -5)
    after = Kept(LAST, days_ago(1, 10), "out", -5)

    assert expected_refusal([intake, count, between], between) is None
    assert live([intake, count, between]) == 2
    assert expected_refusal([intake, count, after], after) == "log_more_than_left"
    assert expected_refusal([intake, count]) is None
