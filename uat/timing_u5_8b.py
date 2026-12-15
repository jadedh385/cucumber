"""U5.8b G5 timing: the pages that now cross count units, at 10×.

The U5.1b load (plain plant batches and vessel families), then times the
Transfer page from a vessel batch and from a plant batch (both list the other
place's batches, `destinations`), the Subculture page, and a plant's page.
`DB_NAME=cucumber_timing`, freshly made and migrated, then from the repo root

    PYTHONPATH=.:uat .venv/bin/python uat/timing_u5_8b.py 10000
"""

import sys
import uuid

import timing_u0_10a as t  # noqa: E402  (sets Django up)
import timing_u5_1b as growth_load  # noqa: E402
from django.contrib.auth.models import User  # noqa: E402
from django.db import connection  # noqa: E402
from django.urls import reverse  # noqa: E402

from cucumber.events.services import NewBatch, NewEvent, save_operation  # noqa: E402
from cucumber.events.subculture import session_batches  # noqa: E402
from scripts import timing_10x as base  # noqa: E402
from scripts import timing_login as login  # noqa: E402

TARGET = "< 2 s"  # design §10


def busiest_vessel_batch() -> tuple[int, int]:
    """(plant, batch): an open Lab vessel batch outside S0 of the plant with most."""
    [plant] = base.column(
        "SELECT plant_id FROM batches WHERE count_unit = 'vessel' "
        "AND status = 'open' AND stage_code <> 'S0' "
        "GROUP BY plant_id ORDER BY count(*) DESC LIMIT 1"
    )
    [batch] = base.column(
        "SELECT id FROM batches WHERE count_unit = 'vessel' AND status = 'open' "
        "AND stage_code <> 'S0' AND plant_id = %s ORDER BY id LIMIT 1",
        [plant],
    )
    return plant, batch


def nursery_batch(tech: User, plant: int) -> int:
    """A plant batch in the Nursery at A1: the other place the Transfer lists."""
    operation = uuid.uuid4()
    new = NewBatch(
        plant_id=plant,
        origin="intake",
        location_code="nursery",
        count_unit="plant",
        container_type_code="box",
    )
    save_operation(
        operation, tech, [NewEvent("intake", new_batch=new, qty_in=25, stage_to="A1")]
    )
    return session_batches(operation).get().pk


def main() -> None:
    base.check_database(connection.settings_dict["NAME"])
    batches = int(sys.argv[1])
    with connection.cursor() as cursor:
        cursor.execute("SET statement_timeout = 0")
        growth_load.load(batches)
        admin = login.load(login.LoginScale())[0]
        cursor.execute(f"SET statement_timeout = '{t.STATEMENT_LIMIT_SECONDS}s'")
    plant_id, vessel = busiest_vessel_batch()
    plant = nursery_batch(
        User.objects.get(username="timing-tech@example.com"),
        plant_id,
    )
    timed = [
        ("Transfer page, vessel batch", reverse("batch_transfer", args=[vessel])),
        ("Transfer page, plant batch", reverse("batch_transfer", args=[plant])),
        ("Subculture page, vessel batch", reverse("batch_subculture", args=[vessel])),
        ("Subculture page, plant batch", reverse("batch_subculture", args=[plant])),
    ]
    slowest = t.Slowest()
    rows = ["| Page, as Admin | Queries | Median | p95 | Target (p95) |"]
    rows.append("|---|--:|--:|--:|--|")
    with connection.execute_wrapper(slowest):
        client = login.log_in(admin)
        rows += [f"{t.page_row(slowest, client, n, u)} {TARGET} |" for n, u in timed]
    loaded = base.column("SELECT count(*) FROM batches")[0]
    sys.stdout.write(
        f"Loaded: {loaded:,} batches.\n\n"
        + "\n".join(rows)
        + f"\n\n## Slowest statements (the limit is {t.STATEMENT_LIMIT_SECONDS} s)\n\n"
        f"{slowest.table()}\n"
    )


if __name__ == "__main__":
    main()
