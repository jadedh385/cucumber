"""U1.5 G5 timing (AC21): the Subculture, Quarantine and Release pages and saves
at 10× data.

Same set-up as timing_u1_4b.py: `DB_NAME=cucumber_timing`, migrated, then from
the repo root

    PYTHONPATH=.:uat .venv/bin/python uat/timing_u1_5.py

Each run takes one unit from a different typical batch, so none runs dry; the
busy batch (2,000 events) takes one unit per run.
"""

import sys
import uuid
from collections.abc import Callable

import timing_u0_10a as t  # noqa: E402
from django.db import connection  # noqa: E402
from django.urls import reverse  # noqa: E402

from cucumber.batches.services import start_batch  # noqa: E402
from cucumber.batches.tests.conftest import a_start  # noqa: E402
from cucumber.events.entries import LogEntry, log_entry  # noqa: E402
from cucumber.events.subculture import (  # noqa: E402
    Session,
    quarantine,
    release,
    subculture_session,
)
from scripts import timing_10x as base  # noqa: E402
from scripts import timing_login as login  # noqa: E402

RUNS = 30
SESSION = Session(
    taken=1,
    children=1,
    per_child=1,
    count_unit="plant",
    container_type_code="jar",
    media_code="M001",
    stage_code="P1",
)
START_QTY = 500  # more than the runs take, so no batch runs dry
BUSY_EVENTS = 2_000  # as the loader's busy batch
STARTED_BY_US = 3 * RUNS  # lab batches for the three save kinds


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
    # The loader's batches are all in the nursery with no stage; Subculture works
    # only in the Lab, so start real Lab batches (an intake each, with a stage).
    plant = base.column("SELECT id FROM plants ORDER BY id LIMIT 1")[0]
    lab = [
        start_batch(uuid.uuid4(), staff.tech, plant, a_start(qty=START_QTY)).batch_ids[
            0
        ]
        for _ in range(STARTED_BY_US)
    ]
    busy = start_batch(
        uuid.uuid4(), staff.tech, plant, a_start(qty=START_QTY)
    ).batch_ids[0]
    for _ in range(BUSY_EVENTS):
        log_entry(uuid.uuid4(), staff.tech, busy, LogEntry("count", START_QTY))
    # Five runs' worth of typical batches per save kind; none is the busy one.
    typical = lab
    sources = {
        "Subculture": typical[:RUNS],
        "Quarantine": typical[RUNS : 2 * RUNS],
        "Release": typical[2 * RUNS : 3 * RUNS],
    }

    slowest = t.Slowest()
    page_rows = ["| Page, as Admin | Queries | Median | p95 |", "|---|--:|--:|--:|"]
    with connection.execute_wrapper(slowest):
        client = login.log_in(admin)
        for name, view in (
            ("Subculture page", "batch_subculture"),
            ("Quarantine page", "batch_quarantine"),
        ):
            url = reverse(view, args=[busy])
            page_rows.append(t.page_row(slowest, client, f"{name}, busy batch", url))
        page_rows.append(
            t.page_row(
                slowest,
                client,
                "Batch page, busy batch (before any child)",
                reverse("batch", args=[busy]),
            )
        )

        def sub(batch_ids: list[int]) -> Callable[[int], object]:
            return lambda n: subculture_session(
                uuid.uuid4(), staff.tech, batch_ids[n], SESSION
            )

        def hold(batch_ids: list[int]) -> Callable[[int], object]:
            return lambda n: quarantine(uuid.uuid4(), staff.tech, batch_ids[n], 1)

        # Release needs a quarantined batch: quarantine one unit of each first.
        held = []
        for batch_id in sources["Release"]:
            saved = quarantine(uuid.uuid4(), staff.tech, batch_id, 1)
            held.append(saved.batch_ids[0])

        def free(batch_ids: list[int]) -> Callable[[int], object]:
            return lambda n: release(uuid.uuid4(), staff.tech, batch_ids[n])

        save_rows = ["| Save, as Tech | Median | p95 |", "|---|--:|--:|"]
        save_rows.append(
            row(
                "Subculture, typical batch",
                base.timed(sub(sources["Subculture"]), RUNS),
            )
        )
        save_rows.append(
            row("Subculture, busy batch", base.timed(sub([busy] * RUNS), RUNS))
        )
        save_rows.append(
            row(
                "Quarantine, typical batch",
                base.timed(hold(sources["Quarantine"]), RUNS),
            )
        )
        save_rows.append(row("Release, typical batch", base.timed(free(held), RUNS)))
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
