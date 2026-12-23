"""U2.2 G5 timing: the due list, its home tile and the reader at 10× data.

The U5.1b load: half the 10,000 batches are plain Nursery ones (never listed),
the rest are Lab families ten generations deep. Every stage is then given 1
day, so every open Lab batch is due or overdue: the worst case for the list.
`DB_NAME=cucumber_timing`, freshly made and migrated, then from the repo root

    PYTHONPATH=.:uat .venv/bin/python uat/timing_u2_2.py 10000
"""

import datetime
import sys

import time_machine  # noqa: E402
import timing_u0_10a as t  # noqa: E402  (sets Django up)
import timing_u5_1b as growth_load  # noqa: E402
from django.db import connection  # noqa: E402
from django.urls import reverse  # noqa: E402

from cucumber.batches.due import due_counts, rows_on  # noqa: E402
from cucumber.core.audit import SYSTEM, audited  # noqa: E402
from cucumber.core.dates import bangkok_today  # noqa: E402
from scripts import timing_10x as base  # noqa: E402
from scripts import timing_login as login  # noqa: E402

RUNS = 20
TARGET = "< 2 s"  # the same bar as the other lists at 10×


def row(name: str, summary: base.Summary) -> str:
    return f"| {name} | {summary.median:.1f} ms | {summary.p95:.1f} ms |"


def main() -> None:
    base.check_database(connection.settings_dict["NAME"])
    batches = int(sys.argv[1])
    with connection.cursor() as cursor:
        cursor.execute("SET statement_timeout = 0")
        growth_load.load(batches)
        admin = login.load(login.LoginScale())[0]
        with audited(SYSTEM, via=base.LOADED_BY):
            base.run_sql("UPDATE stages SET default_subculture_days = 1")
        base.run_sql("ANALYZE")
        cursor.execute(f"SET statement_timeout = '{t.STATEMENT_LIMIT_SECONDS}s'")
    # The load is dated today and the shortest stage is 1 day, so look two days on.
    travel = time_machine.travel(
        datetime.datetime.now(datetime.UTC) + datetime.timedelta(days=2), tick=True
    )
    travel.start()
    today = bangkok_today()
    listed = len(rows_on(today))
    slowest = t.Slowest()
    page_rows = [
        "| Page, as Admin | Queries | Median | p95 |",
        "|---|--:|--:|--:|",
    ]
    with connection.execute_wrapper(slowest):
        client = login.log_in(admin)
        for name, url in (
            ("Home (runs `due_counts`)", reverse("home")),
            ("Due list, every Lab batch due", reverse("subculture_due")),
        ):
            page_rows.append(t.page_row(slowest, client, name, url))
        service = [
            "| Reader | Median | p95 |",
            "|---|--:|--:|",
            row("`rows_on`", base.timed(lambda n: rows_on(today), RUNS)),
            row("`due_counts`", base.timed(lambda n: due_counts(today), RUNS)),
        ]
    travel.stop()
    sys.stdout.write(
        f"Loaded {batches:,} batches; {listed:,} listed (target p95 {TARGET}).\n\n"
        "## Pages\n\n"
        + "\n".join(page_rows)
        + "\n\n## Readers\n\n"
        + "\n".join(service)
        + f"\n\n## Slowest statements (the limit is {t.STATEMENT_LIMIT_SECONDS} s)\n\n"
        + f"{slowest.table()}\n"
    )


if __name__ == "__main__":
    main()
