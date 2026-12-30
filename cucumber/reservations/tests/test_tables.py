"""U5.7 AC2, design §3: the two tables refuse bad and changed rows themselves.

Plain SQL, as every schema test: the database must hold even when the service
is skipped. The columns, links, grants and trail arguments are in the shared
`core/tests` lists.
"""

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from cucumber.core.tests.rows import (
    as_int,
    fetch_all,
    fetch_one,
    make_batch,
    make_event,
    refused_by,
    run,
)
from cucumber.reservations.tests.support import (
    TABLES,
    insert_release,
    insert_reservation,
)

pytestmark = pytest.mark.django_db

EVENT_IDS = "SELECT last_value FROM events_id_seq"
RULES = ("append_only", "audit", "id_from_sequence", "truncate_noticed")


@pytest.mark.parametrize(
    ("rule", "values"),
    [
        ("reservation_quantity_valid", {"quantity": 0}),
        ("reservation_quantity_valid", {"quantity": -1}),
        ("reservation_order_id_valid", {"order_id": ""}),
        ("reservation_order_id_valid", {"order_id": " SO-1"}),
        ("reservation_order_id_valid", {"order_id": "x" * 61}),
    ],
)
def test_s3_a_reservation_row_must_be_valid(
    plant: int, user: int, rule: str, values: dict[str, object]
) -> None:
    insert_reservation(plant, user)  # a good row goes in

    with refused_by(rule):
        insert_reservation(plant, user, **values)


@pytest.mark.parametrize(
    ("rule", "values"),
    [
        ("release_quantity_valid", {"quantity": 0}),
        ("release_reason_valid", {"reason": "changed_mind"}),
        ("release_reason_valid", {"reason": ""}),
    ],
)
def test_s3_a_release_row_must_be_valid(
    plant: int, user: int, rule: str, values: dict[str, object]
) -> None:
    reservation = insert_reservation(plant, user)
    insert_release(reservation, user)

    with refused_by(rule):
        insert_release(reservation, user, **values)


@pytest.mark.parametrize("table", TABLES)
def test_ac2_no_row_is_ever_changed_or_deleted_even_by_the_owner(
    plant: int, user: int, table: str
) -> None:
    insert_release(insert_reservation(plant, user), user)
    before = fetch_all(f"SELECT * FROM {table}")  # noqa: S608

    with refused_by(f"{table}_append_only"):
        run(f"UPDATE {table} SET quantity = 1")  # noqa: S608
    with refused_by(f"{table}_append_only"):
        run(f"DELETE FROM {table}")  # noqa: S608

    assert fetch_all(f"SELECT * FROM {table}") == before  # noqa: S608


def test_f1_events_reservations_and_releases_share_one_order_of_ids(
    plant: int, user: int
) -> None:
    batch = make_batch(plant, user)

    ids = [
        make_event(batch, user, "count", counted_qty=1),
        reservation := insert_reservation(plant, user),
        make_event(batch, user, "count", counted_qty=2),
        insert_release(reservation, user),
    ]

    assert ids == sorted(set(ids))
    assert as_int(fetch_one(EVENT_IDS)[0]) == ids[-1]


@pytest.mark.parametrize("table", TABLES)
def test_s3_each_table_has_its_four_triggers(table: str) -> None:
    found = fetch_all(
        "SELECT t.tgname FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid"
        " WHERE c.relname = %s AND NOT t.tgisinternal",
        [table],
    )

    assert {row[0] for row in found} == {f"{table}_{rule}" for rule in RULES}


@pytest.mark.parametrize("table", TABLES)
@pytest.mark.parametrize("rule", RULES)
def test_s3_the_guard_check_reports_a_missing_trigger(table: str, rule: str) -> None:
    run(f"DROP TRIGGER {table}_{rule} ON {table}")

    with pytest.raises(CommandError, match=f"{table}_{rule}"):
        call_command("cucumber_check_guards")


def test_s3_a_plant_s_reservations_are_found_by_an_index() -> None:
    found = fetch_all(
        "SELECT indexdef FROM pg_indexes WHERE tablename = 'reservations'"
    )

    assert any("(plant_id" in str(row[0]) for row in found), found
