"""U0.10b G5 timing: the three Lists pages at 10× data, as the Admin.

Reuses U0.10a's loader and page timer (`uat/timing_u0_10a.py`). Same set-up:
`DB_NAME=cucumber_timing`, migrated (0009 included), then from the repo root

    PYTHONPATH=.:uat .venv/bin/python uat/timing_u0_10b.py
"""

import sys

import timing_u0_10a as t  # noqa: E402
from django.db import connection  # noqa: E402
from django.urls import reverse  # noqa: E402

from cucumber.references.models import MediaCode  # noqa: E402
from scripts import timing_10x as base  # noqa: E402
from scripts import timing_login as login  # noqa: E402


def main() -> None:
    base.check_database(connection.settings_dict["NAME"])
    scale, login_scale = base.Scale(), login.LoginScale()
    with connection.cursor() as cursor:
        cursor.execute("SET statement_timeout = 0")
        base.load(scale)
        accounts = login.load(login_scale)
        cursor.execute(f"SET statement_timeout = '{t.STATEMENT_LIMIT_SECONDS}s'")
    code = MediaCode.objects.order_by("code").values_list("code", flat=True)[0]
    slowest = t.Slowest()
    rows = ["| Page, as | Queries | Median | p95 |", "|---|--:|--:|--:|"]
    with connection.execute_wrapper(slowest):
        client = login.log_in(accounts[0])  # accounts[0] is the Admin
        for name, url in (
            ("Lists", reverse("lists")),
            ("Item", reverse("list_item", args=["media_codes", code])),
            ("Add", reverse("list_item_new", args=["media_codes"])),
        ):
            rows.append(t.page_row(slowest, client, f"{name}, admin", url))
    sys.stdout.write(
        f"## Lists pages\n\n" + "\n".join(rows) + f"\n\n{slowest.table()}\n"
    )


if __name__ == "__main__":
    main()
