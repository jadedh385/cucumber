"""U1.8 G5 timing (AC18): the review queue, the home count and a 25-item mark at 10×.

Same set-up as timing_u1_7.py: `DB_NAME=cucumber_timing`, migrated, then from
the repo root

    PYTHONPATH=.:uat .venv/bin/python uat/timing_u1_8.py

The loader leaves 7,000 entries waiting (a week's worth), all the Tech's, so
the Supervisor and the Admin both see them. Each mark run takes its own 25
items, so no run repeats an item.
"""

import sys

import timing_u0_10a as t  # noqa: E402
from django.db import connection  # noqa: E402
from django.urls import reverse  # noqa: E402

from cucumber.accounts.permissions import Role  # noqa: E402
from cucumber.accounts.services import replace_role  # noqa: E402
from cucumber.core.audit import SYSTEM, audited  # noqa: E402
from cucumber.events.reviews import REVIEW_MAX_ITEMS, review_items, waiting_count  # noqa: E402
from scripts import timing_10x as base  # noqa: E402
from scripts import timing_login as login  # noqa: E402

RUNS = 20
WAITING_OPERATIONS = """SELECT DISTINCT operation_id FROM events e
    WHERE NOT EXISTS (SELECT 1 FROM event_reviews r WHERE r.event_id = e.id)
    ORDER BY operation_id LIMIT %s"""
NEWEST_WAITING_WEEK = """SELECT to_char(max(occurred_at AT TIME ZONE 'Asia/Bangkok'),
    'IYYY"-W"IW') FROM events e
    WHERE NOT EXISTS (SELECT 1 FROM event_reviews r WHERE r.event_id = e.id)"""


def main() -> None:
    base.check_database(connection.settings_dict["NAME"])
    scale, login_scale = base.Scale(), login.LoginScale()
    with connection.cursor() as cursor:
        cursor.execute("SET statement_timeout = 0")
        staff = base.load(scale)
        accounts = login.load(login_scale)
        cursor.execute(NEWEST_WAITING_WEEK)
        week = cursor.fetchone()[0]
        cursor.execute(WAITING_OPERATIONS, [REVIEW_MAX_ITEMS * RUNS])
        operations = [row[0] for row in cursor.fetchall()]
        cursor.execute(f"SET statement_timeout = '{t.STATEMENT_LIMIT_SECONDS}s'")
    admin, supervisor = accounts[0], accounts[1]
    slowest = t.Slowest()
    rows = ["| Page | Queries | Median | p95 | Target |", "|---|--:|--:|--:|--|"]
    with connection.execute_wrapper(slowest):
        admin_client = login.log_in(admin)
        rows.append(
            t.page_row(
                slowest, admin_client, "Queue, Admin, All", reverse("review_queue")
            )
            + " < 300 ms |"
        )
        with audited(SYSTEM, via=base.LOADED_BY):
            replace_role(supervisor, Role.SUPERVISOR)
        sup_client = login.log_in(supervisor)
        rows.append(
            t.page_row(
                slowest,
                sup_client,
                f"Queue, Supervisor, week {week}",
                f"{reverse('review_queue')}?week={week}",
            )
            + " < 300 ms |"
        )
        rows.append(
            t.page_row(slowest, sup_client, "Home, Supervisor", reverse("home"))
            + " < 150 ms |"
        )
        count = base.timed(lambda n: waiting_count(staff.supervisor), RUNS)
        mark = base.timed(
            lambda n: review_items(
                staff.supervisor,
                operations[n * REVIEW_MAX_ITEMS : (n + 1) * REVIEW_MAX_ITEMS],
            ),
            RUNS,
        )
    sys.stdout.write(
        "## Pages\n\n"
        + "\n".join(rows)
        + f"\n\n`waiting_count` alone (home link): median {count.median:.1f} ms, "
        + f"p95 {count.p95:.1f} ms (target < 150 ms)\n"
        + f"\n## Mark {REVIEW_MAX_ITEMS} items\n\n"
        + f"Median {mark.median:.1f} ms, p95 {mark.p95:.1f} ms (target < 70 ms)\n"
        + f"\n## Slowest statements (the limit is {t.STATEMENT_LIMIT_SECONDS} s)\n\n"
        + f"{slowest.table()}\n"
    )


if __name__ == "__main__":
    main()
