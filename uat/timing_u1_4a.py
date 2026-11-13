"""U1.4a G5 timing: the batch history and the log pages at 10× data.

Reuses U0.10a's loader and page timer. Same set-up: `DB_NAME=cucumber_timing`,
migrated, then from the repo root

    PYTHONPATH=.:uat .venv/bin/python uat/timing_u1_4a.py

The loader makes 10,000 batches of 36 events and one busy batch of 2,000
events. The history is unpaged at U1.4a (design §8): this records what it costs
on the busy batch, and a page limit is added only if that is over the limit
set in the design.
"""

import sys
import uuid
from collections.abc import Callable

import timing_u0_10a as t  # noqa: E402
from django.contrib.auth.models import User  # noqa: E402
from django.db import connection  # noqa: E402
from django.urls import reverse  # noqa: E402

from cucumber.events.entries import LogEntry, log_entry  # noqa: E402
from scripts import timing_10x as base  # noqa: E402
from scripts import timing_login as login  # noqa: E402

RUNS = 30
ENTRIES = {
    "Count": LogEntry("count", 5),
    "Contamination": LogEntry("contamination", 1, reason_code="contamination_fungal"),
    "Out": LogEntry("out", 1, reason_code="out_given_away"),
    "Sale": LogEntry("sale", 1, sale_channel="shopify", order_id="SO-TIMING"),
    "Loss": LogEntry("loss", 1, reason_code="loss_rot"),
}


def saver(by: User, batch_ids: list[int], entry: LogEntry) -> Callable[[int], object]:
    """The save for run `n`: one entry on the n-th batch."""

    def save(n: int) -> object:
        return log_entry(uuid.uuid4(), by, batch_ids[n], entry)

    return save


def save_row(name: str, summary: base.Summary) -> str:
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
    typical = base.column("SELECT id FROM batches ORDER BY id LIMIT %s", [RUNS * 6])
    busy = base.column("SELECT id FROM batches ORDER BY id DESC LIMIT 1")[0]

    slowest = t.Slowest()
    page_rows = ["| Page, as | Queries | Median | p95 |", "|---|--:|--:|--:|"]
    with connection.execute_wrapper(slowest):
        client = login.log_in(admin)
        for name, batch_id in (("typical", typical[0]), ("busy, 2,000 events", busy)):
            page_rows.append(
                t.page_row(
                    slowest,
                    client,
                    f"Batch page and history, {name}",
                    reverse("batch", args=[batch_id]),
                )
            )
        for action in ("count", "contamination", "out", "sale", "loss"):
            page_rows.append(
                t.page_row(
                    slowest,
                    client,
                    f"{action.title()} page, busy batch",
                    reverse(f"batch_{action}", args=[busy]),
                )
            )
        # Each action gets its own batches, five apart, so no batch runs dry.
        save_rows = ["| Save | Median | p95 |", "|---|--:|--:|"]
        for number, (name, entry) in enumerate(ENTRIES.items()):
            ids = typical[number::5]
            summary = base.timed(saver(staff.tech, ids, entry), RUNS)
            save_rows.append(save_row(f"{name}, typical batch", summary))
        summary = base.timed(saver(staff.tech, [busy] * RUNS, ENTRIES["Count"]), RUNS)
        save_rows.append(save_row("Count, busy batch", summary))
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
