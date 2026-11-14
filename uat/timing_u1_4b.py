"""U1.4b G5 timing: the batch history ("Not checked"), the event, Void and
Correct pages, and the Void and Correct saves, at 10× data.

Same set-up as timing_u1_4a.py: `DB_NAME=cucumber_timing`, migrated, then from
the repo root

    PYTHONPATH=.:uat .venv/bin/python uat/timing_u1_4b.py

Voids and corrections each use a different count event, so no run meets an
entry an earlier run already fixed.
"""

import sys
import uuid
from collections.abc import Callable

import timing_u0_10a as t  # noqa: E402
from django.db import connection  # noqa: E402
from django.urls import reverse  # noqa: E402

from cucumber.events.services import correct, void  # noqa: E402
from scripts import timing_10x as base  # noqa: E402
from scripts import timing_login as login  # noqa: E402

RUNS = 30
CORRECTED_COUNT = 100_000  # high, so no later Out drops the batch below zero
BUSY_COUNTS = (
    "SELECT id FROM events WHERE batch_id = %s AND action = 'count' ORDER BY id"
)
# One count per batch, so a typical batch is fixed once.
TYPICAL_COUNTS = """SELECT min(id) FROM events WHERE action = 'count'
                    GROUP BY batch_id ORDER BY 1 LIMIT %s"""


def reason(applies_to: str) -> str:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT code FROM reasons WHERE applies_to = %s AND active LIMIT 1",
            [applies_to],
        )
        return str(cursor.fetchone()[0])


def counts_of(batch_id: int) -> list[int]:
    return base.column(BUSY_COUNTS, [batch_id])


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
    typical = base.column("SELECT id FROM batches ORDER BY id LIMIT 1")[0]
    busy = base.column("SELECT id FROM batches ORDER BY id DESC LIMIT 1")[0]
    busy_counts = counts_of(busy)
    typical_counts = base.column(TYPICAL_COUNTS, [2 * RUNS])
    void_reason, fix_reason = reason("void"), reason("correction")

    slowest = t.Slowest()
    page_rows = ["| Page, as Admin | Queries | Median | p95 |", "|---|--:|--:|--:|"]
    with connection.execute_wrapper(slowest):
        client = login.log_in(admin)
        pages: list[tuple[str, str, int]] = [
            ("Batch page and history, typical", "batch", typical),
            ("Batch page and history, busy, 2,000 events", "batch", busy),
        ]
        for name, view, args in pages:
            page_rows.append(
                t.page_row(slowest, client, name, reverse(view, args=[args]))
            )
        for name, view in (
            ("Event page", "event"),
            ("Void page", "event_void"),
            ("Correct page", "event_correct"),
        ):
            url = reverse(view, args=[busy_counts[-1]])
            page_rows.append(t.page_row(slowest, client, f"{name}, busy batch", url))

        def voider(ids: list[int]) -> Callable[[int], object]:
            return lambda n: void(
                staff.supervisor, ids[n], void_reason, "", operation_id=uuid.uuid4()
            )

        def corrector(ids: list[int]) -> Callable[[int], object]:
            return lambda n: correct(
                staff.supervisor,
                ids[n],
                fix_reason,
                counted_qty=CORRECTED_COUNT,
                operation_id=uuid.uuid4(),
            )

        save_rows = ["| Save, as Supervisor | Median | p95 |", "|---|--:|--:|"]
        # The first RUNS counts go to Void, the next RUNS to Correct.
        for name, ids in (
            ("busy batch", busy_counts),
            ("typical batch", typical_counts),
        ):
            save_rows.append(row(f"Void, {name}", base.timed(voider(ids[:RUNS]), RUNS)))
            save_rows.append(
                row(
                    f"Correct, {name}",
                    base.timed(corrector(ids[RUNS : 2 * RUNS]), RUNS),
                )
            )
    sys.stdout.write(
        "## Pages\n\n"
        + "\n".join(page_rows)
        + "\n\n## Saves\n\n"
        + "\n".join(save_rows)
        + f"\n\n## Slowest statements (the limit is {t.STATEMENT_LIMIT_SECONDS} s)\n\n"
        + f"{slowest.table()}\n"
    )


if __name__ == "__main__":
    main()
