"""U5.7 AC3, F1 (property test): the ledger against a model of plain values.

A random walk of reserve, release, sale, Void, Correction and Count on one
plant with a batch of plants and a batch of vessels. After every step the open
quantities, and their oldest-first order, must equal the model's, and every
refusal must be the one the model expects.
"""

import random
from collections.abc import Callable
from dataclasses import dataclass, replace

import pytest
from django.contrib.auth.models import User

from cucumber.batches.tests.available_stock import plants_at
from cucumber.core.refusals import Refused
from cucumber.core.tests.stock import live_count, log
from cucumber.events.services import correct, void
from cucumber.reservations.tests.support import (
    LINE,
    SHOPIFY,
    orders_of,
    released,
    reserved,
    sold,
    vessels_at_p4,
)

pytestmark = pytest.mark.django_db

SEEDS = [1, 2, 3, 4]
STEPS = 40
PLENTY = 900  # so no sale is ever refused for stock
PER_VESSEL = 3
ORDERS = ["SO-1", "so-1", "SO-2"]  # the first two are one order (F9)
KINDS = ["reserve", "reserve", "release", "sale", "sale", "void", "correct", "count"]

Key = tuple[str, str]


@dataclass(frozen=True)
class Kept:
    """One saved row, in save order."""

    id: int
    kind: str  # reserve, release or sale
    key: Key
    qty: int  # in plants
    batch: int = 0
    is_void: bool = False


def walk(kept: list[Kept]) -> dict[Key, tuple[int, int]]:
    """Each open key: (since, open), oldest first."""
    found: dict[Key, tuple[int, int]] = {}
    for row in kept:
        since, still = found.get(row.key, (row.id, 0))
        if row.kind == "reserve":
            found[row.key] = (row.id if still == 0 else since, still + row.qty)
        elif not row.is_void:
            found[row.key] = (since, max(0, still - row.qty))
    still_open = [(key, value) for key, value in found.items() if value[1] > 0]
    return dict(sorted(still_open, key=lambda item: item[1][0]))


def refusal(call: Callable[[], int | None]) -> tuple[int | None, str | None]:
    """(what it returned, the rule that refused it)."""
    try:
        return call(), None
    except Refused as refused:
        return None, refused.rule


@dataclass
class Walk:
    rng: random.Random
    supervisor: User
    tech: User
    admin: User
    plant: int
    batches: dict[int, int]  # batch id → plants per unit sold
    kept: list[Kept]

    def a_key(self) -> tuple[str, str]:
        return self.rng.choice([SHOPIFY, LINE]), self.rng.choice(ORDERS)

    def open_now(self, key: Key) -> int:
        return walk(self.kept).get(key, (0, 0))[1]

    def reserve(self) -> None:
        channel, order = self.a_key()
        key, qty = (channel, order.lower()), self.rng.randint(1, 9)
        expected = "reservation_exists" if self.open_now(key) else None
        made, rule = refusal(
            lambda: reserved(self.supervisor, self.plant, qty, order, channel)
        )
        assert rule == expected, (key, qty)
        if made is not None:
            self.kept.append(Kept(made, "reserve", key, qty))

    def release(self) -> None:
        made = [row for row in self.kept if row.kind == "reserve"]
        if not made:
            return
        target, qty = self.rng.choice(made), self.rng.randint(1, 9)
        expected = "release_more_than_open" if qty > self.open_now(target.key) else None
        _, rule = refusal(lambda: released(self.supervisor, target.id, qty))
        assert rule == expected, (target, qty)
        if rule is None:
            self.kept.append(Kept(0, "release", target.key, qty))

    def sale(self) -> None:
        channel, order = self.a_key()
        key, qty = (channel, order.lower()), self.rng.randint(1, 5)
        batch = self.rng.choice(list(self.batches))
        is_repeat = any(
            (row.kind, row.key, row.batch, row.is_void) == ("sale", key, batch, False)
            for row in self.kept
        )
        made, rule = refusal(lambda: sold(self.tech, batch, qty, order, channel))
        assert rule == ("sale_already_recorded" if is_repeat else None), (key, batch)
        if made is not None:
            plants = qty * self.batches[batch]
            self.kept.append(Kept(made, "sale", key, plants, batch))

    def a_sale(self) -> int | None:
        """The position of a sale that still counts."""
        at = [
            position
            for position, row in enumerate(self.kept)
            if row.kind == "sale" and not row.is_void
        ]
        return self.rng.choice(at) if at else None

    def void(self) -> None:
        if (at := self.a_sale()) is not None:
            void(self.admin, self.kept[at].id, "void_wrong_batch")
            self.kept[at] = replace(self.kept[at], is_void=True)

    def correct(self) -> None:
        if (at := self.a_sale()) is None:
            return
        row = self.kept[at]
        per, qty = self.batches[row.batch], self.rng.randint(1, 5)
        if qty * per == row.qty:
            return  # U1.4b F10: restating the same number is refused
        correct(self.admin, row.id, "correction_wrong_quantity", qty_out=qty)
        self.kept[at] = replace(row, qty=qty * per)

    def count(self) -> None:
        """Changes stock, never what is reserved."""
        batch = self.rng.choice(list(self.batches))
        log(self.tech, batch, "count", counted_qty=live_count(batch) - 1)


@pytest.mark.parametrize("seed", SEEDS)
def test_ac3_the_open_quantity_is_the_walk_over_the_saved_rows(
    supervisor: User, tech: User, admin: User, held: int, seed: int
) -> None:
    plants = plants_at(tech, held, PLENTY)
    vessels = vessels_at_p4(tech, held, PLENTY, per=PER_VESSEL)
    rng = random.Random(seed)  # noqa: S311 (a repeatable walk, not a secret)
    at = Walk(rng, supervisor, tech, admin, held, {plants: 1, vessels: PER_VESSEL}, [])

    for step in range(STEPS):
        getattr(at, rng.choice(KINDS))()

        found = [
            ((each.channel, each.order_id.lower()), (each.since_id, each.quantity))
            for each in orders_of(held)
        ]
        assert found == list(walk(at.kept).items()), (seed, step, at.kept)


def test_the_model_itself_never_goes_below_zero_and_keeps_save_order() -> None:
    """Self-check: 5 reserved, 7 sold, 2 reserved again is 2 open since the
    second; with the sale voided it is 7 since the first."""
    key = (SHOPIFY, "so-1")
    first, sale = Kept(1, "reserve", key, 5), Kept(2, "sale", key, 7)
    again = Kept(3, "reserve", key, 2)

    assert walk([first, sale, again]) == {key: (3, 2)}
    assert walk([first, replace(sale, is_void=True), again]) == {key: (1, 7)}
