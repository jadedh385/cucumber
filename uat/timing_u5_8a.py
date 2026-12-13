"""U5.8a G5 timing: every reader of the plants figure at 10×.

The U5.1b load (plain plant batches and vessel families), then every vessel
batch outside `S0` gets a plants-per-vessel number, so the "about" paths run.
Times the Dashboard, the three growth tables with a list behind each, a
medium's results and a plant's page. `DB_NAME=cucumber_timing`, freshly made
and migrated, then from the repo root

    PYTHONPATH=.:uat .venv/bin/python uat/timing_u5_8a.py 10000
"""

import sys

import timing_u0_10a as t  # noqa: E402  (sets Django up)
import timing_u5_1b as growth_load  # noqa: E402
from django.db import connection  # noqa: E402
from django.urls import reverse  # noqa: E402

from cucumber.batches.models import Batch  # noqa: E402
from cucumber.core.audit import SYSTEM, audited  # noqa: E402
from scripts import timing_10x as base  # noqa: E402
from scripts import timing_login as login  # noqa: E402

TARGET = "< 2 s"  # design §10
NUMBER = 5  # plants in each vessel
ALL_TIME = "?from=&to="


def main() -> None:
    base.check_database(connection.settings_dict["NAME"])
    batches = int(sys.argv[1])
    with connection.cursor() as cursor:
        cursor.execute("SET statement_timeout = 0")
        growth_load.load(batches)
        admin = login.load(login.LoginScale())[0]
        with audited(SYSTEM, via=base.LOADED_BY):
            Batch.objects.filter(count_unit="vessel").exclude(stage_id="S0").update(
                plants_per_vessel=NUMBER
            )
        cursor.execute(f"SET statement_timeout = '{t.STATEMENT_LIMIT_SECONDS}s'")
    numbered = base.column(
        "SELECT count(*) FROM batches WHERE plants_per_vessel IS NOT NULL"
    )[0]
    plant = base.column(
        "SELECT plant_id FROM batches WHERE plants_per_vessel IS NOT NULL "
        "GROUP BY plant_id ORDER BY count(*) DESC LIMIT 1"
    )[0]
    home = reverse("metrics")
    timed = [
        ("Dashboard, all time", f"{home}{ALL_TIME}"),
        ("Dashboard, plant with numbered vessels", f"{home}{ALL_TIME}&plant={plant}"),
        ("Plant page", reverse("plant", args=[plant])),
        ("Medium results, M001", reverse("medium_results", args=["M001"])),
        *growth_load.pages(admin),
    ]
    slowest = t.Slowest()
    rows = ["| Page, as Admin | Queries | Median | p95 | Target (p95) |"]
    rows.append("|---|--:|--:|--:|--|")
    with connection.execute_wrapper(slowest):
        client = login.log_in(admin)
        rows += [f"{t.page_row(slowest, client, n, u)} {TARGET} |" for n, u in timed]
    loaded = base.column("SELECT count(*) FROM batches")[0]
    sys.stdout.write(
        f"Loaded: {loaded:,} batches, {numbered:,} vessel batches with a number.\n\n"
        + "\n".join(rows)
        + f"\n\n## Slowest statements (the limit is {t.STATEMENT_LIMIT_SECONDS} s)\n\n"
        f"{slowest.table()}\n"
    )


if __name__ == "__main__":
    main()
