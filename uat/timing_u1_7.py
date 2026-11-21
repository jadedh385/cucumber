"""U1.7 G5 timing (AC19): the home tile, the count sheet page and its save at 10× data.

Same set-up as timing_u1_6.py: `DB_NAME=cucumber_timing`, migrated, then from
the repo root

    PYTHONPATH=.:uat .venv/bin/python uat/timing_u1_7.py

The loader's 10,000 batches belong to Collection plants, so the sheet page lists
all of them (a worst case, about 100 times AC19's 100 batches). The saves count
100 distinct batches each run, as AC19 says; the check step is the same writes
rolled back.
"""

import sys
import uuid

import timing_u0_10a as t  # noqa: E402
from django.db import connection  # noqa: E402
from django.urls import reverse  # noqa: E402

from cucumber.core.dates import bangkok_today  # noqa: E402
from cucumber.events.counts import (
    CountSheet,
    count_sheet,
    overdue_count,
    write_count_sheet,
)  # noqa: E402
from cucumber.events.previews import preview_counts  # noqa: E402
from scripts import timing_10x as base  # noqa: E402
from scripts import timing_login as login  # noqa: E402

RUNS = 20
SHEET_BATCHES = 100  # AC19


def row(name: str, summary: base.Summary) -> str:
    return f"| {name} | {summary.median:.1f} ms | {summary.p95:.1f} ms |"


def main() -> None:
    base.check_database(connection.settings_dict["NAME"])
    scale, login_scale = base.Scale(), login.LoginScale()
    with connection.cursor() as cursor:
        cursor.execute("SET statement_timeout = 0")
        staff = base.load(scale)
        accounts = login.load(login_scale)
        cursor.execute(f"SET statement_timeout = '{t.STATEMENT_LIMIT_SECONDS}s'")
    admin = accounts[0]
    ids = base.column(
        "SELECT b.id FROM batches b JOIN plants p ON p.id = b.plant_id"
        " WHERE p.full_name LIKE 'Timing plant %%' ORDER BY b.id"
    )  # the loader's own, not any imported (some are closed)
    # Each run counts its own 100 batches, so a run never repeats a number.
    groups = [ids[n * SHEET_BATCHES : (n + 1) * SHEET_BATCHES] for n in range(RUNS * 2)]

    def sheet(n: int) -> CountSheet:
        return CountSheet({pk: 1 for pk in groups[n]})

    slowest = t.Slowest()
    page_rows = ["| Page, as Admin | Queries | Median | p95 |", "|---|--:|--:|--:|"]
    with connection.execute_wrapper(slowest):
        client = login.log_in(admin)
        for name, url in (
            ("Home (runs `overdue_count`)", reverse("home")),
            ("Count sheet, all open Collection batches", reverse("count_sheet")),
        ):
            page_rows.append(t.page_row(slowest, client, name, url))
        save_rows = ["| Tech, 100 batches | Median | p95 |", "|---|--:|--:|"]
        today = bangkok_today()
        save_rows.append(
            row(
                "`overdue_count` alone",
                base.timed(lambda n: overdue_count(today), RUNS),
            )
        )
        save_rows.append(
            row(
                "Check step",
                base.timed(
                    lambda n: preview_counts(
                        staff.tech,
                        lambda: write_count_sheet(uuid.uuid4(), staff.tech, sheet(n)),
                    ),
                    RUNS,
                ),
            )
        )
        save_rows.append(
            row(
                "Save",
                base.timed(
                    lambda n: count_sheet(uuid.uuid4(), staff.tech, sheet(RUNS + n)),
                    RUNS,
                ),
            )
        )
    sys.stdout.write(
        "## Pages\n\n"
        + "\n".join(page_rows)
        + "\n\n## Services\n\n"
        + "\n".join(save_rows)
        + f"\n\n## Slowest statements (the limit is {t.STATEMENT_LIMIT_SECONDS} s)\n\n"
        + f"{slowest.table()}\n"
    )


if __name__ == "__main__":
    main()
