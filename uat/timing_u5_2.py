"""U5.2 G5 timing: the Plants list and the plant page at 10× (design §10).

The load is `scripts/timing_10x.py`'s 10× (3,000 plants, 10,001 batches), every
batch put at `P4` so it counts, the first list page's 50 plants put in the
Portfolio, and one plant given 300 more batches (the counted list has no limit:
G4 follow-up). Same set-up as timing_u5_1b.py: `DB_NAME=cucumber_timing`,
freshly made and migrated, then from the repo root

    PYTHONPATH=.:uat .venv/bin/python uat/timing_u5_2.py
"""

import sys
from dataclasses import replace

import timing_u0_10a as t  # noqa: E402  (sets Django up)
from django.db import connection  # noqa: E402
from django.urls import reverse  # noqa: E402

from cucumber.batches.availability import sellable  # noqa: E402
from cucumber.core.audit import SYSTEM, audited  # noqa: E402
from scripts import timing_10x as base  # noqa: E402
from scripts import timing_login as login  # noqa: E402

PAGE_SIZE = 50
BUSY_BATCHES = 300
TARGET = "< 2 s"


def listed_plants() -> list[int]:
    """The first page of the Plants list, in its order."""
    return base.column(
        "SELECT p.id FROM plants p JOIN genera g ON g.code = p.genus_code "
        "ORDER BY g.name, p.name_key, p.id LIMIT %s",
        [PAGE_SIZE],
    )


def load() -> int:
    """Returns the busy plant."""
    scale = base.Scale()
    staff = base.load(scale)
    busy = base.column("SELECT id FROM plants ORDER BY id LIMIT 1")[0]
    first = scale.batches + 2  # after the 10× load and its long-history batch
    with audited(SYSTEM, via=base.LOADED_BY):
        base.load_batches(
            first,
            first + BUSY_BATCHES - 1,
            scale.events_per_batch,
            replace(scale, plants=1),
            staff.tech,
        )
        base.run_sql("UPDATE batches SET stage_code = 'P4'")
        for number, plant in enumerate(listed_plants(), start=1):
            params: base.SqlParams = {
                "sku": f"PHL{number:03}",
                "plant": plant,
                "by": staff.tech.pk,
            }
            base.run_sql(
                "INSERT INTO skus (sku, plant_id, genus_code, assigned_by) "
                "VALUES (%(sku)s, %(plant)s, 'PHL', %(by)s)",
                params,
            )
            base.run_sql(
                "UPDATE plants SET sku = %(sku)s, status = 'portfolio' "
                "WHERE id = %(plant)s",
                params,
            )
    base.run_sql("ANALYZE")
    return busy


def main() -> None:
    base.check_database(connection.settings_dict["NAME"])
    with connection.cursor() as cursor:
        cursor.execute("SET statement_timeout = 0")
        busy = load()
        admin = login.load(login.LoginScale())[0]
        cursor.execute(f"SET statement_timeout = '{t.STATEMENT_LIMIT_SECONDS}s'")
    listed = listed_plants()
    typical = next(plant for plant in listed if plant != busy)
    found = sellable(listed)
    # A load that counts nothing would time empty pages and still pass.
    if not all(each.units_available > 0 for each in found.values()):
        raise SystemExit(f"the load counts nothing for some listed plant: {found}")
    timed = [
        (f"Plants list, {PAGE_SIZE} plants", reverse("plants")),
        ("Plant page, typical", reverse("plant", args=[typical])),
        (
            f"Plant page, {BUSY_BATCHES}+ counted batches",
            reverse("plant", args=[busy]),
        ),
    ]
    slowest = t.Slowest()
    rows = ["| Page, as Admin | Queries | Median | p95 | Target (p95) |"]
    rows.append("|---|--:|--:|--:|--|")
    sizes = []
    with connection.execute_wrapper(slowest):
        client = login.log_in(admin)
        for name, url in timed:
            rows.append(f"{t.page_row(slowest, client, name, url)} {TARGET} |")
            sizes.append(f"- {name}: {len(client.get(url).content) / 1024:,.0f} KB")
    batches = base.column("SELECT count(*) FROM batches")[0]
    plants = base.column("SELECT count(*) FROM plants")[0]
    sys.stdout.write(
        f"Loaded: {plants:,} plants, {batches:,} batches.\n\n"
        + "\n".join(rows)
        + "\n\n## Page sizes\n\n"
        + "\n".join(sizes)
        + f"\n\n## Slowest statements (the limit is {t.STATEMENT_LIMIT_SECONDS} s)\n\n"
        f"{slowest.table()}\n"
    )


if __name__ == "__main__":
    main()
