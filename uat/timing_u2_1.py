"""U2.1 G5 timing: the line page and the plant page, a 500-batch line, at 10×.

The U5.1b load, then one wide line on the first plant: a top batch and
8 children per batch for three generations (1 + 8 + 64 + 512 = 585 batches),
so the plant page reads that line plus the plant's own five families.
`DB_NAME=cucumber_timing`, freshly made and migrated, then from the repo root

    PYTHONPATH=.:uat .venv/bin/python uat/timing_u2_1.py 10000
"""

import sys
import uuid

import timing_u0_10a as t  # noqa: E402  (sets Django up)
import timing_u5_1b as growth_load  # noqa: E402
from django.contrib.auth.models import User  # noqa: E402
from django.db import connection  # noqa: E402
from django.urls import reverse  # noqa: E402

from cucumber.events.services import NewBatch, NewEvent, save_operation  # noqa: E402
from cucumber.events.subculture import (  # noqa: E402
    Session,
    session_batches,
    subculture_session,
)
from scripts import timing_10x as base  # noqa: E402
from scripts import timing_login as login  # noqa: E402

TARGET = "< 1 s"  # design AC12
WIDTH = 8  # children per parent; the Subculture page allows 20
GENERATIONS = 3  # 1 + 8 + 64 + 512 = 585 batches
UNITS = growth_load.UNITS


def children_of(tech: User, parent: int) -> list[int]:
    session = Session(
        taken=1,
        children=WIDTH,
        per_child=UNITS,
        count_unit="vessel",
        container_type_code="jar",
        media_code=growth_load.MEDIUM,
        stage_code="P1",
    )
    operation = uuid.uuid4()
    subculture_session(operation, tech, parent, session)
    return list(session_batches(operation).values_list("pk", flat=True))


def wide_line(tech: User, plant: int) -> int:
    """The top batch of a 585-batch line."""
    top = NewBatch(
        plant_id=plant,
        origin="intake",
        location_code="lab",
        count_unit="vessel",
        container_type_code="jar",
    )
    operation = uuid.uuid4()
    entry = NewEvent(
        "intake",
        new_batch=top,
        qty_in=UNITS,
        stage_to="P0",
        media_code=growth_load.MEDIUM,
    )
    save_operation(operation, tech, [entry])
    [root] = session_batches(operation).values_list("pk", flat=True)
    generation = [root]
    for _ in range(GENERATIONS):
        generation = [c for parent in generation for c in children_of(tech, parent)]
    return root


def main() -> None:
    base.check_database(connection.settings_dict["NAME"])
    batches = int(sys.argv[1])
    with connection.cursor() as cursor:
        cursor.execute("SET statement_timeout = 0")
        growth_load.load(batches)
        admin = login.load(login.LoginScale())[0]
        plant = base.column("SELECT id FROM plants ORDER BY id")[0]
        top = wide_line(User.objects.get(username="timing-tech@example.com"), plant)
        base.run_sql("ANALYZE")
        cursor.execute(f"SET statement_timeout = '{t.STATEMENT_LIMIT_SECONDS}s'")
    in_line = base.column("SELECT count(*) FROM batches WHERE plant_id = %s", [plant])[
        0
    ]
    timed = [
        ("Line page, 585-batch line", reverse("batch_line", args=[top])),
        ("Plant page, that plant", reverse("plant", args=[plant])),
    ]
    slowest = t.Slowest()
    rows = ["| Page, as Admin | Queries | Median | p95 | Target (p95) |"]
    rows.append("|---|--:|--:|--:|--|")
    sizes = []
    with connection.execute_wrapper(slowest):
        client = login.log_in(admin)
        for name, url in timed:
            rows.append(f"{t.page_row(slowest, client, name, url)} {TARGET} |")
            sizes.append(f"- {name}: {len(client.get(url).content) / 1024:,.0f} KB")
    loaded = base.column("SELECT count(*) FROM batches")[0]
    sys.stdout.write(
        f"Loaded: {loaded:,} batches; the plant has {in_line:,}.\n\n"
        + "\n".join(rows)
        + "\n\n## Page sizes\n\n"
        + "\n".join(sizes)
        + f"\n\n## Slowest statements (the limit is {t.STATEMENT_LIMIT_SECONDS} s)\n\n"
        f"{slowest.table()}\n"
    )


if __name__ == "__main__":
    main()
