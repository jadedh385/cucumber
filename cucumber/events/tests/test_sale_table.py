"""U1.4a AC3, AC8, design §3: what the database itself refuses.

`events 0003_sale` adds the `sale` action, `sale_channel` and `order_id` with
their checks, and widens `event_reason_required` to Contamination and Out.
`references 0010`–`0012` add the `sale_channels` list, the `contamination`
and `out` reason lists, and their seed rows. Rows here are written straight
into the tables, as the owner, so each check is met with no service in front.

Red until G3: none of the columns, checks, list or rows exist yet.
"""

from typing import Any

import pytest
from django.db import DatabaseError, transaction

from cucumber.core.tests.rows import (
    as_system,
    fetch_all,
    fetch_one,
    insert,
    make_batch,
    make_event,
    make_plant,
    refused_by,
    rule_name,
    run,
)
from cucumber.core.tests.trail import system_id

pytestmark = pytest.mark.django_db

SALE: dict[str, Any] = {"sale_channel": "shopify", "order_id": "SO-1042", "qty_out": 1}


@pytest.fixture
def batch(user: int) -> int:
    return make_batch(make_plant(user), user)


# ------------------------------------------------------------- a sale (AC8)
def test_ac8_a_sale_with_its_channel_and_order_id_is_kept(
    batch: int, user: int
) -> None:
    event = make_event(batch, user, "sale", **SALE)

    assert fetch_one(
        "SELECT action, sale_channel, order_id FROM events WHERE id = %s", [event]
    ) == ("sale", "shopify", "SO-1042")


@pytest.mark.parametrize(
    ("changed", "rule"),
    [
        ({"sale_channel": None}, "event_sale_channel"),
        ({"order_id": None}, "event_sale_order_id"),
        ({"order_id": " SO-1042"}, "event_order_id_valid"),
        ({"order_id": "SO-1042 "}, "event_order_id_valid"),
        ({"order_id": ""}, "event_order_id_valid"),
        ({"order_id": "x" * 61}, "event_order_id_valid"),
        ({"qty_out": 0}, "event_sale_shape"),
        ({"qty_in": 1, "qty_out": 0}, "event_sale_shape"),
    ],
    ids=[
        "no-channel",
        "no-order-id",
        "space-before",
        "space-after",
        "empty",
        "61-characters",
        "nothing-out",
        "units-in",
    ],
)
def test_ac8_a_sale_missing_or_bad_is_refused(
    batch: int, user: int, changed: dict[str, Any], rule: str
) -> None:
    with refused_by(rule):
        make_event(batch, user, "sale", **{**SALE, **changed})


def test_ac8_a_sale_carries_no_reason(batch: int, user: int) -> None:
    with refused_by("event_sale_no_reason"):
        make_event(batch, user, "sale", reason="loss", **SALE)


def test_ac8_an_unknown_channel_is_refused_by_its_key(batch: int, user: int) -> None:
    """A foreign key is checked at commit, so ask for it now."""
    with pytest.raises(DatabaseError) as caught, transaction.atomic():
        make_event(batch, user, "sale", **{**SALE, "sale_channel": "tiktok"})
        run("SET CONSTRAINTS ALL IMMEDIATE")

    name = rule_name(caught.value) or ""
    assert name.startswith("events_sale_channel"), name
    assert name.endswith("_fk_sale_channels_code"), name


@pytest.mark.parametrize("action", ["out", "contamination", "loss", "count", "split"])
def test_ac8_only_a_sale_carries_a_channel(batch: int, user: int, action: str) -> None:
    with refused_by("event_sale_channel"):
        make_event(batch, user, action, sale_channel="shopify", **reason_for(action))


@pytest.mark.parametrize("action", ["out", "contamination", "count"])
def test_ac8_only_a_sale_carries_an_order_id(
    batch: int, user: int, action: str
) -> None:
    with refused_by("event_sale_order_id"):
        make_event(batch, user, action, order_id="SO-1", **reason_for(action))


def reason_for(action: str) -> dict[str, Any]:
    """What an `action` row needs beside the channel, so only it is refused."""
    if action in ("out", "contamination", "loss"):
        return {"reason": action, "qty_out": 1}
    if action == "count":
        return {"counted_qty": 1}
    return {"qty_out": 1}


# --------------------------------------------------------- reasons (AC3)
@pytest.mark.parametrize("action", ["contamination", "out"])
def test_ac3_contamination_and_out_need_a_reason(
    batch: int, user: int, action: str
) -> None:
    with refused_by("event_reason_required"):
        make_event(batch, user, action, qty_out=1)


@pytest.mark.parametrize("action", ["contamination", "out"])
def test_ac3_with_a_reason_they_are_kept(batch: int, user: int, action: str) -> None:
    make_event(batch, user, action, reason=action, qty_out=1)


# ------------------------------------------------------- the seeded rows (§3.2)
def labels_of(applies_to: str) -> set[str]:
    rows = fetch_all(
        "SELECT label FROM reasons WHERE applies_to = %s AND active", [applies_to]
    )
    return {str(row[0]) for row in rows}


def test_q1_the_contamination_reasons() -> None:
    assert labels_of("contamination") == {
        "Fungal",
        "Bacterial",
        "Pest",
        "Unknown",
        "Other",
    }


def test_q1_the_out_reasons() -> None:
    assert labels_of("out") == {"Given away", "Used for a trial", "Discarded", "Other"}


def test_q1_the_reason_codes_follow_the_u02a_rule() -> None:
    codes = {
        str(row[0])
        for row in fetch_all(
            "SELECT code FROM reasons WHERE applies_to IN ('contamination', 'out')"
        )
    }

    assert {"contamination_fungal", "out_given_away", "out_used_for_a_trial"} <= codes


def test_q1_loss_keeps_its_six_reasons() -> None:
    assert len(labels_of("loss")) == 6


def test_q5_the_four_channels_are_seeded() -> None:
    rows = fetch_all("SELECT code, label, active FROM sale_channels ORDER BY code")

    assert [tuple(row) for row in rows] == [
        ("line", "LINE", True),
        ("other", "Other", True),
        ("shopify", "Shopify", True),
        ("walk_in", "Walk-in", True),
    ]


def test_s3_2_the_seeded_channels_were_written_as_system() -> None:
    rows = fetch_all(
        "SELECT actor_id FROM audit_log WHERE table_name = 'sale_channels'"
        " AND action = 'insert'"
    )

    assert len(rows) == 4
    assert {row[0] for row in rows} == {system_id()}


@pytest.mark.parametrize(
    "code", ["Shopify", "s", "1shop", "shop-ify", "x" * 33], ids=str
)
def test_s3_2_a_channel_code_has_the_container_type_shape(code: str) -> None:
    with refused_by("sale_channels_code_format"):
        make_channel(code, "A channel")


def test_s3_2_a_channel_label_is_unique(user: int) -> None:
    with refused_by("sale_channels_label_unique"):
        make_channel("shopify_two", "Shopify")


def make_channel(code: str, label: str) -> None:
    with as_system():
        insert("sale_channels", {"code": code, "label": label, "active": True}, "code")
