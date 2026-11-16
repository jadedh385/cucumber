"""U1.6 G5 timing (AC21): the Stage change and Transfer pages and saves at 10× data.

Same set-up as timing_u1_5.py: `DB_NAME=cucumber_timing`, migrated, then from
the repo root

    PYTHONPATH=.:uat .venv/bin/python uat/timing_u1_6.py

Each run moves one unit from a different typical Lab batch, so none runs dry;
the busy batch (2,000 events) is a source for one run of each kind.
"""

import sys
import uuid

import timing_u0_10a as t  # noqa: E402
from django.db import connection  # noqa: E402
from django.urls import reverse  # noqa: E402

from cucumber.batches.services import start_batch  # noqa: E402
from cucumber.batches.tests.conftest import a_start  # noqa: E402
from cucumber.events.entries import LogEntry, log_entry  # noqa: E402
from cucumber.events.moves import Move, stage_change, transfer  # noqa: E402
from scripts import timing_10x as base  # noqa: E402
from scripts import timing_login as login  # noqa: E402

RUNS = 30
START_QTY = 500  # more than the runs take, so no batch runs dry
BUSY_EVENTS = 2_000  # as the loader's busy batch
KINDS = 3  # stage change, transfer to a new batch, transfer to an existing one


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
    # The loader's batches are all in the nursery; both pages need Lab batches
    # at a stage, so start real ones (an intake each).
    plant = base.column("SELECT id FROM plants ORDER BY id LIMIT 1")[0]

    def lab() -> int:
        saved = start_batch(uuid.uuid4(), staff.tech, plant, a_start(qty=START_QTY))
        return saved.batch_ids[0]

    sources = [lab() for _ in range(KINDS * RUNS)]
    busy = lab()
    for _ in range(BUSY_EVENTS):
        log_entry(uuid.uuid4(), staff.tech, busy, LogEntry("count", START_QTY))
    staging, new_batch, existing = (
        sources[:RUNS],
        sources[RUNS : 2 * RUNS],
        sources[2 * RUNS :],
    )
    # One open Nursery batch of this plant to transfer into.
    first = transfer(uuid.uuid4(), staff.tech, busy, Move(1, None, "A1", None))
    destination = first.batch_ids[-1]

    slowest = t.Slowest()
    page_rows = ["| Page, as Admin | Queries | Median | p95 |", "|---|--:|--:|--:|"]
    with connection.execute_wrapper(slowest):
        client = login.log_in(admin)
        for name, view in (
            ("Stage change page", "batch_stage_change"),
            ("Transfer page", "batch_transfer"),
        ):
            url = reverse(view, args=[busy])
            page_rows.append(t.page_row(slowest, client, f"{name}, busy batch", url))

        def change(n: int) -> object:
            return stage_change(uuid.uuid4(), staff.tech, staging[n], "P4")

        def to_new(n: int) -> object:
            move = Move(1, None, "A1", None)
            return transfer(uuid.uuid4(), staff.tech, new_batch[n], move)

        def to_existing(n: int) -> object:
            move = Move(1, destination, None, None)
            return transfer(uuid.uuid4(), staff.tech, existing[n], move)

        save_rows = ["| Save, as Tech | Median | p95 |", "|---|--:|--:|"]
        for name, run in (
            ("Stage change, typical batch", change),
            ("Transfer to a new batch, typical batch", to_new),
            ("Transfer to an existing batch, typical batch", to_existing),
        ):
            save_rows.append(row(name, base.timed(run, RUNS)))
        # Busy source: its moves are one-offs (each is a different new batch).
        busy_summary = base.timed(
            lambda n: transfer(
                uuid.uuid4(), staff.tech, busy, Move(1, None, "A1", None)
            ),
            RUNS,
        )
        save_rows.append(row("Transfer to a new batch, busy batch", busy_summary))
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
