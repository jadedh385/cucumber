"""U3.4b G5 timing: the results page, its batch list and the comments at 10×.

The worst case: every batch on one medium, each with a year of entries, all
"before version 1", so one unpaged batch list holds them all. Same set-up as
timing_u1_8.py: `DB_NAME=cucumber_timing`, freshly made and migrated, then from
the repo root (the number is the batches; today is 1,000, 10× is 10,000)

    PYTHONPATH=.:uat .venv/bin/python uat/timing_u3_4b.py 10000
"""

import sys
import uuid

import timing_u0_10a as t  # noqa: E402  (sets Django up)
from django.db import connection  # noqa: E402
from django.urls import reverse  # noqa: E402

from cucumber.core.audit import SYSTEM, audited  # noqa: E402
from cucumber.events.services import split  # noqa: E402
from scripts import timing_10x as base  # noqa: E402
from scripts import timing_login as login  # noqa: E402

CODE = "M001"
SPLIT_EVERY = 100  # one batch in this many has a split child
COMMENTS = 1_000
TARGET = "< 300 ms"


def load(batches: int) -> None:
    scale = base.Scale(batches=batches)
    with audited(SYSTEM, via=base.LOADED_BY):
        staff = base.make_staff()
        base.seed_reference_rows()
        base.load_plants(scale, staff.tech)
        base.load_batches(
            1, batches, scale.events_per_batch, scale, staff.tech, medium=CODE
        )
        base.run_sql(
            """INSERT INTO media_comments (media_code, body, created_by)
               SELECT %(code)s, 'Timing comment ' || n, %(tech)s
               FROM generate_series(1, %(comments)s) AS n""",
            {"code": CODE, "tech": staff.tech.pk, "comments": COMMENTS},
        )
    for batch_id in base.column("SELECT id FROM batches ORDER BY id")[::SPLIT_EVERY]:
        split(uuid.uuid4(), staff.tech, batch_id, 1, "timing")
    base.run_sql("ANALYZE")


def main() -> None:
    base.check_database(connection.settings_dict["NAME"])
    batches = int(sys.argv[1])
    with connection.cursor() as cursor:
        cursor.execute("SET statement_timeout = 0")
        load(batches)
        admin = login.load(login.LoginScale())[0]
        cursor.execute(f"SET statement_timeout = '{t.STATEMENT_LIMIT_SECONDS}s'")
    results = reverse("medium_results", args=[CODE])
    behind = reverse("medium_results_batches", args=[CODE])
    pages = (
        ("Medium (20 of 1,000 comments)", reverse("medium", args=[CODE])),
        ("All comments, page 1", reverse("medium_comments", args=[CODE])),
        ("Results", results),
        (f"Batch list ({batches:,} batches)", f"{behind}?v=none&unit=plant"),
    )
    slowest = t.Slowest()
    rows = ["| Page, as Admin | Queries | Median | p95 | Target (p95) |"]
    rows.append("|---|--:|--:|--:|--|")
    with connection.execute_wrapper(slowest):
        client = login.log_in(admin)
        for name, url in pages:
            rows.append(f"{t.page_row(slowest, client, name, url)} {TARGET} |")
        size = len(client.get(pages[-1][1]).content)
    events = base.column("SELECT count(*) FROM events")[0]
    sys.stdout.write(
        f"Loaded: {batches:,} batches on {CODE}, {events:,} entries.\n\n"
        + "\n".join(rows)
        + f"\n\nBatch list size: {size / 1024:,.0f} KB.\n\n"
        f"## Slowest statements (the limit is {t.STATEMENT_LIMIT_SECONDS} s)\n\n"
        f"{slowest.table()}\n"
    )


if __name__ == "__main__":
    main()
