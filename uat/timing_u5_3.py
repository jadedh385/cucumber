"""U5.3 G5 timing: the Dashboard at 10×, and a list behind its biggest bar.

Same load as timing_u5_1b.py, all of it logged by one Tech, so "Just me" as that
Tech is its worst case. `DB_NAME=cucumber_timing`, freshly made and migrated,
then from the repo root

    PYTHONPATH=.:uat .venv/bin/python uat/timing_u5_3.py 10000
"""

import sys
from urllib.parse import urlencode

import timing_u0_10a as t  # noqa: E402  (sets Django up)
import timing_u5_1b as growth_load  # noqa: E402
from django.contrib.auth.models import User  # noqa: E402
from django.db import connection  # noqa: E402
from django.urls import reverse  # noqa: E402

from cucumber.batches.dashboard import stage_now  # noqa: E402
from cucumber.core.audit import SYSTEM, audited  # noqa: E402
from scripts import timing_10x as base  # noqa: E402
from scripts import timing_login as login  # noqa: E402

TARGET = "< 2 s"  # design §10


def main() -> None:
    base.check_database(connection.settings_dict["NAME"])
    batches = int(sys.argv[1])
    with connection.cursor() as cursor:
        cursor.execute("SET statement_timeout = 0")
        growth_load.load(batches)
        admin = login.load(login.LoginScale())[0]
        tech = User.objects.get(username="timing-tech@example.com")
        with audited(SYSTEM, via=base.LOADED_BY):
            tech.set_password(login.PASSWORD)
            tech.save()
        cursor.execute(f"SET statement_timeout = '{t.STATEMENT_LIMIT_SECONDS}s'")
    plant = base.column(
        "SELECT plant_id FROM batches GROUP BY plant_id ORDER BY count(*) DESC LIMIT 1"
    )[0]
    bar = max(stage_now(admin, None), key=lambda cell: cell.batches)
    behind = urlencode(
        {
            "stage": bar.stage,
            "unit": bar.count_unit,
            "quarantined": str(int(bar.is_quarantined)),
        }
    )
    home = reverse("metrics")
    timed = [
        ("Dashboard, opening dates", admin, home),
        ("Dashboard, all time", admin, f"{home}?from=&to="),
        ("Dashboard, one plant (most batches)", admin, f"{home}?plant={plant}"),
        ('Dashboard, "Just me", all time', tech, f"{home}?from=&to=&me=on"),
        (
            f"Chart 1 list, biggest bar ({bar.batches:,} batches)",
            admin,
            f"{reverse('metrics_now')}?{behind}",
        ),
    ]
    slowest = t.Slowest()
    rows = ["| Page | Queries | Median | p95 | Target (p95) |"]
    rows.append("|---|--:|--:|--:|--|")
    sizes = []
    with connection.execute_wrapper(slowest):
        clients = {user.pk: login.log_in(user) for user in (admin, tech)}
        for name, user, url in timed:
            client = clients[user.pk]
            rows.append(f"{t.page_row(slowest, client, name, url)} {TARGET} |")
            sizes.append(f"- {name}: {len(client.get(url).content) / 1024:,.0f} KB")
    loaded = base.column("SELECT count(*) FROM batches")[0]
    events = base.column("SELECT count(*) FROM events")[0]
    sys.stdout.write(
        f"Loaded: {loaded:,} batches, {events:,} entries.\n\n"
        + "\n".join(rows)
        + "\n\n## Page sizes\n\n"
        + "\n".join(sizes)
        + f"\n\n## Slowest statements (the limit is {t.STATEMENT_LIMIT_SECONDS} s)\n\n"
        f"{slowest.table()}\n"
    )


if __name__ == "__main__":
    main()
