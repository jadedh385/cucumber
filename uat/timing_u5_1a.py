"""U5.1a G5 timing: the Metrics tables and a batch list at 10×.

`scripts/timing_10x.py`'s load, put on several media, with splits and
contamination. Entries are all within the last 6 days (the oldest an entry may
be), so the default 12 weeks and "all time" both count every batch: the worst
case for each. Same set-up as timing_u3_4b.py: `DB_NAME=cucumber_timing`,
freshly made and migrated, then from the repo root (the number is the batches;
today is 1,000, 10× is 10,000)

    PYTHONPATH=.:uat .venv/bin/python uat/timing_u5_1a.py 10000
"""

import sys
import uuid
from urllib.parse import urlencode

import timing_u0_10a as t  # noqa: E402  (sets Django up)
from django.contrib.auth.models import User  # noqa: E402
from django.db import connection  # noqa: E402
from django.urls import reverse  # noqa: E402

from cucumber.batches.metrics import By, Period, cells, metric_batches  # noqa: E402
from cucumber.core.audit import SYSTEM, audited  # noqa: E402
from cucumber.events.services import NewEvent, save_operation, split  # noqa: E402
from scripts import timing_10x as base  # noqa: E402
from scripts import timing_login as login  # noqa: E402

MEDIA = ("M001", "M002", "M003", "M004")
SPLIT_EVERY = 100  # one batch in this many has a split child
CONTAMINATED_EVERY = 10
TARGET = "< 2 s"  # design §10
ALL_TIME = {"from": "", "to": ""}


def load(batches: int) -> base.Staff:
    scale = base.Scale(batches=batches)
    share = batches // len(MEDIA)
    with audited(SYSTEM, via=base.LOADED_BY):
        staff = base.make_staff()
        base.seed_reference_rows()
        base.run_sql(
            """INSERT INTO reasons (code, label, applies_to, active) VALUES
               ('contamination_fungal', 'Fungal', 'contamination', true)
               ON CONFLICT DO NOTHING"""
        )
        base.load_plants(scale, staff.tech)
        for number, code in enumerate(MEDIA):
            first = number * share + 1
            last = batches if code == MEDIA[-1] else first + share - 1
            base.load_batches(
                first, last, scale.events_per_batch, scale, staff.tech, medium=code
            )
    ids = base.column("SELECT id FROM batches ORDER BY id")
    for batch_id in ids[::SPLIT_EVERY]:
        split(uuid.uuid4(), staff.tech, batch_id, 1, "timing")
    for batch_id in ids[::CONTAMINATED_EVERY]:
        thrown = NewEvent(
            "contamination",
            batch_id=batch_id,
            qty_out=1,
            reason_code="contamination_fungal",
        )
        save_operation(uuid.uuid4(), staff.tech, [thrown])
    base.run_sql("ANALYZE")
    return staff


def table(by: By, dates: dict[str, str] | None = None) -> str:
    return f"{reverse('metrics')}?{urlencode({'by': by.value, **(dates or {})})}"


def behind(admin: User, by: By) -> tuple[str, int]:
    """The longest "all time" batch list of `by`'s table, and its batches."""
    line = max(
        cells(metric_batches(admin, by, Period(None, None)), by),
        key=lambda each: each.batches,
    )
    query = {"by": by.value, "key": line.key, "unit": line.count_unit, **ALL_TIME}
    return f"{reverse('metrics_batches')}?{urlencode(query)}", line.batches


def main() -> None:
    base.check_database(connection.settings_dict["NAME"])
    batches = int(sys.argv[1])
    with connection.cursor() as cursor:
        cursor.execute("SET statement_timeout = 0")
        load(batches)
        admin = login.load(login.LoginScale())[0]
        cursor.execute(f"SET statement_timeout = '{t.STATEMENT_LIMIT_SECONDS}s'")
    week_list, week_size = behind(admin, By.WEEK)
    medium_list, medium_size = behind(admin, By.MEDIUM)
    pages = (
        ("By week, default 12 weeks", table(By.WEEK)),
        ("By week, all time", table(By.WEEK, ALL_TIME)),
        ("By plant, all time", table(By.PLANT, ALL_TIME)),
        ("By medium, all time", table(By.MEDIUM, ALL_TIME)),
        ("By staff, all time", table(By.STAFF, ALL_TIME)),
        ("Output, all time", table(By.OUTPUT, ALL_TIME)),
        (f"Batch list, one week ({week_size:,} batches)", week_list),
        (f"Batch list, one medium ({medium_size:,} batches)", medium_list),
    )
    slowest = t.Slowest()
    rows = ["| Page, as Admin | Queries | Median | p95 | Target (p95) |"]
    rows.append("|---|--:|--:|--:|--|")
    sizes = []
    with connection.execute_wrapper(slowest):
        client = login.log_in(admin)
        for name, url in pages:
            rows.append(f"{t.page_row(slowest, client, name, url)} {TARGET} |")
            sizes.append(f"- {name}: {len(client.get(url).content) / 1024:,.0f} KB")
    events = base.column("SELECT count(*) FROM events")[0]
    sys.stdout.write(
        f"Loaded: {batches:,} batches on {len(MEDIA)} media, {events:,} entries.\n\n"
        + "\n".join(rows)
        + "\n\n## Page sizes\n\n"
        + "\n".join(sizes)
        + f"\n\n## Slowest statements (the limit is {t.STATEMENT_LIMIT_SECONDS} s)\n\n"
        f"{slowest.table()}\n"
    )


if __name__ == "__main__":
    main()
