"""U5.11 G5 timing: cuttings, and what they add to every save, at 10×.

The U5.1b load (plain plant batches and vessel families), a cut on 500 of the
open Lab batches, then the Subculture page, the Multiplication table (which now
skips the cuts) and saves on the busiest batch: `refresh` reads all its entries
for the "nothing to cut" rule. `DB_NAME=cucumber_timing`, freshly made and
migrated, then from the repo root

    PYTHONPATH=.:uat .venv/bin/python uat/timing_u5_11.py 10000
"""

import sys
import uuid

import timing_u0_10a as t  # noqa: E402  (sets Django up)
import timing_u5_1b as growth_load  # noqa: E402
from django.contrib.auth.models import User  # noqa: E402
from django.db import connection  # noqa: E402
from django.urls import reverse  # noqa: E402

from cucumber.events.entries import LogEntry, log_entry  # noqa: E402
from cucumber.events.subculture import Session, subculture_session  # noqa: E402
from scripts import timing_10x as base  # noqa: E402
from scripts import timing_login as login  # noqa: E402

CUT_BATCHES = 500
TARGET = "< 2 s"  # design §10

CUT = Session(
    taken=0,
    children=1,
    per_child=10,
    count_unit="vessel",
    container_type_code="jar",
    media_code=growth_load.MEDIUM,
    stage_code="P1",
)


def cut(tech: User, batch: int) -> None:
    subculture_session(uuid.uuid4(), tech, batch, CUT)


def lab_batches() -> list[int]:
    """Open Lab batches that still hold units, the ones with most entries first."""
    return base.column(
        "SELECT b.id FROM batches b JOIN events e ON e.batch_id = b.id "
        "JOIN locations l ON l.code = b.location_code "
        "WHERE b.status = 'open' AND b.live_count > 0 AND b.stage_code <> 'S0' "
        "AND l.code = 'lab' GROUP BY b.id ORDER BY count(*) DESC, b.id LIMIT %s",
        [CUT_BATCHES],
    )


def main() -> None:
    base.check_database(connection.settings_dict["NAME"])
    batches = int(sys.argv[1])
    with connection.cursor() as cursor:
        cursor.execute("SET statement_timeout = 0")
        growth_load.load(batches)
        admin = login.load(login.LoginScale())[0]
        tech = User.objects.get(username="timing-tech@example.com")
        found = lab_batches()
        for batch in found:
            cut(tech, batch)
        base.run_sql("ANALYZE")
        cursor.execute(f"SET statement_timeout = '{t.STATEMENT_LIMIT_SECONDS}s'")
    busy = found[0]
    # A Count of what it holds: any take-out would run the batch dry.
    [held] = base.column("SELECT live_count FROM batches WHERE id = %s", [busy])
    count = LogEntry("count", held)
    [longest] = base.column(
        "SELECT batch_id FROM events e JOIN batches b ON b.id = e.batch_id "
        "WHERE b.status = 'open' AND b.live_count > 0 "
        "GROUP BY batch_id ORDER BY count(*) DESC, batch_id LIMIT 1"
    )
    [long_held] = base.column("SELECT live_count FROM batches WHERE id = %s", [longest])
    long_count = LogEntry("count", long_held)
    [entries] = base.column(
        "SELECT count(*) FROM events WHERE batch_id = %s", [longest]
    )
    timed = [("Subculture page, busy batch", reverse("batch_subculture", args=[busy]))]
    timed += growth_load.pages(admin)[:1]  # Multiplication, all time
    saves = [
        ("Save cuttings, busy batch", lambda n: cut(tech, busy)),
        (
            "Save a Count, busy batch with cuts",
            lambda n: log_entry(uuid.uuid4(), tech, busy, count),
        ),
        (
            "Save a Count, longest history",
            lambda n: log_entry(uuid.uuid4(), tech, longest, long_count),
        ),
    ]
    slowest = t.Slowest()
    rows = ["| Page or save | Queries | Median | p95 | Target (p95) |"]
    rows.append("|---|--:|--:|--:|--|")
    with connection.execute_wrapper(slowest):
        client = login.log_in(admin)
        rows += [f"{t.page_row(slowest, client, n, u)} {TARGET} |" for n, u in timed]
        for name, action in saves:
            took = base.timed(action, base.RUNS)
            rows.append(
                f"| {name} | | {took.median:.1f} ms | {took.p95:.1f} ms | {TARGET} |"
            )
    loaded = base.column("SELECT count(*) FROM batches")[0]
    sys.stdout.write(
        f"Loaded: {loaded:,} batches, {len(found):,} cut once, "
        f"{entries:,} entries on the batch with the longest history.\n\n"
        + "\n".join(rows)
        + f"\n\n## Slowest statements (the limit is {t.STATEMENT_LIMIT_SECONDS} s)\n\n"
        f"{slowest.table()}\n"
    )


if __name__ == "__main__":
    main()
