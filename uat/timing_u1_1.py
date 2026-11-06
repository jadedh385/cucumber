"""U1.1 G5 timing: plant search, the Plants list and Register at 10× data.

Reuses U0.10a's loader and page timer (`uat/timing_u0_10a.py`). Same set-up:
`DB_NAME=cucumber_timing`, migrated, then from the repo root

    PYTHONPATH=.:uat .venv/bin/python uat/timing_u1_1.py

The loader names every plant "Timing plant N", so every name is close to every
other: the worst case for the trigram look-up, not a typical one.
"""

import sys

import timing_u0_10a as t  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.db import connection  # noqa: E402
from django.urls import reverse  # noqa: E402

from cucumber.plants.models import Plant  # noqa: E402
from cucumber.plants.search import likely_duplicates, search_plants  # noqa: E402
from scripts import timing_10x as base  # noqa: E402
from scripts import timing_login as login  # noqa: E402

CLOSE_NAME = "timing plnat 1500"  # a typo of a loaded name: the close-match path
RUNS = 30


def function_row(name: str, call) -> str:  # type: ignore[no-untyped-def]
    call()  # warm
    summary = base.timed(lambda n: call(), RUNS)
    return f"| {name} | {summary.median:.1f} ms | {summary.p95:.1f} ms |"


def main() -> None:
    base.check_database(connection.settings_dict["NAME"])
    scale, login_scale = base.Scale(), login.LoginScale()
    with connection.cursor() as cursor:
        cursor.execute("SET statement_timeout = 0")
        base.load(scale)
        accounts = login.load(login_scale)
        cursor.execute(f"SET statement_timeout = '{t.STATEMENT_LIMIT_SECONDS}s'")
    call_command("cucumber_flag", "plants_add", "on")  # off until switched on
    genus = Plant.objects.values_list("genus_id", flat=True)[0]
    slowest = t.Slowest()
    page_rows = ["| Page, as | Queries | Median | p95 |", "|---|--:|--:|--:|"]
    with connection.execute_wrapper(slowest):
        client = login.log_in(accounts[0])  # accounts[0] is the Admin
        for name, url in (
            ("Plants list", reverse("plants")),
            ("Plants list, page 3", reverse("plants") + "?page=3"),
            ("Search, exact name", reverse("plants") + "?q=timing plant 1500"),
            ("Search, close match", reverse("plants") + f"?q={CLOSE_NAME}"),
            ("Search, genus only", reverse("plants") + f"?q={genus}"),
            ("Register form", reverse("plant_new")),
        ):
            page_rows.append(t.page_row(slowest, client, f"{name}, admin", url))
    function_rows = [
        "| Look-up | Median | p95 |",
        "|---|--:|--:|",
        function_row(
            "search_plants, exact", lambda: search_plants("timing plant 1500")
        ),
        function_row("search_plants, close", lambda: search_plants(CLOSE_NAME)),
        function_row(
            "likely_duplicates (Register)", lambda: likely_duplicates(genus, CLOSE_NAME)
        ),
    ]
    sys.stdout.write(
        "## Plant pages\n\n"
        + "\n".join(page_rows)
        + "\n\n## Look-ups\n\n"
        + "\n".join(function_rows)
        + f"\n\n## Slowest statements (the limit is {t.STATEMENT_LIMIT_SECONDS} s)\n\n"
        + f"{slowest.table()}\n"
    )


if __name__ == "__main__":
    main()
