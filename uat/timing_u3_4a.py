"""U3.4a G5 timing: the media pages and a save at 10× (and far more history).

Today there are 7 media codes and no recipes, so this loads 70 codes with 50
versions each, every version at the 30-row cap (105,000 rows), through the
real save service. Same set-up as timing_u1_8.py: `DB_NAME=cucumber_timing`,
freshly made and migrated, then from the repo root

    PYTHONPATH=.:uat .venv/bin/python uat/timing_u3_4a.py
"""

import sys

import timing_u0_10a as t  # noqa: E402  (sets Django up)
from django.db import connection  # noqa: E402
from django.urls import reverse  # noqa: E402

from cucumber.media.services import Line, Recipe, save_version  # noqa: E402
from cucumber.references.lists import ListName  # noqa: E402
from cucumber.references.services import add_item, add_named  # noqa: E402
from scripts import timing_10x as base  # noqa: E402
from scripts import timing_login as login  # noqa: E402

CODES = 70
VERSIONS = 50
ROWS = 30
COMPONENTS = 200
UNITS = 20
RUNS = 30
TARGET = "< 300 ms"


def recipe(keys: list[str], unit: str, version: int) -> Recipe:
    lines = tuple(Line(key, f"{row + 1}.5", unit) for row, key in enumerate(keys))
    return Recipe("MS", "5.8", f"Timing note {version}", lines)


def main() -> None:
    base.check_database(connection.settings_dict["NAME"])
    admin = login.load(login.LoginScale())[0]
    components = [
        add_named(admin, ListName.MEDIA_COMPONENTS, f"Component {n}").code
        for n in range(COMPONENTS)
    ]
    unit = [
        add_named(admin, ListName.MEDIA_UNITS, f"Unit {n}").code for n in range(UNITS)
    ][0]
    codes = [
        add_item(admin, ListName.MEDIA_CODES, f"T{n:03}", f"Timing medium {n}").code
        for n in range(CODES)
    ]
    keys = components[:ROWS]
    for code in codes:
        for version in range(VERSIONS):
            save_version(
                admin,
                code,
                recipe(keys, unit, version),
                reason="Timing load",
                based_on=version or None,
            )
    with connection.cursor() as cursor:
        cursor.execute("ANALYZE")
        cursor.execute(f"SET statement_timeout = '{t.STATEMENT_LIMIT_SECONDS}s'")
    slowest = t.Slowest()
    code = codes[0]
    pages = (
        ("Overview", reverse("media")),
        ("Medium (50 versions)", reverse("medium", args=[code])),
        ("Old version", reverse("medium_version", args=[code, 1])),
        ("Compare", f"{reverse('medium_compare', args=[code])}?a=1&b={VERSIONS}"),
        ("Edit form", reverse("medium_edit", args=[code])),
    )
    rows = ["| Page, as Admin | Queries | Median | p95 | Target (p95) |"]
    rows.append("|---|--:|--:|--:|--|")
    with connection.execute_wrapper(slowest):
        client = login.log_in(admin)
        for name, url in pages:
            rows.append(f"{t.page_row(slowest, client, name, url)} {TARGET} |")
        save = base.timed(
            lambda n: save_version(
                admin,
                code,
                recipe(keys, unit, VERSIONS + n),
                reason="Timing save",
                based_on=VERSIONS + n,
            ),
            RUNS,
        )
    sys.stdout.write(
        f"Loaded: {CODES} codes × {VERSIONS} versions × {ROWS} rows "
        f"({CODES * VERSIONS * ROWS:,} rows), {COMPONENTS} components, "
        f"{UNITS} units.\n\n## Pages\n\n" + "\n".join(rows) + "\n\n## Save\n\n"
        f"One {ROWS}-row version: median {save.median:.1f} ms, p95 "
        f"{save.p95:.1f} ms (target {TARGET})\n\n"
        f"## Slowest statements (the limit is {t.STATEMENT_LIMIT_SECONDS} s)\n\n"
        f"{slowest.table()}\n"
    )


if __name__ == "__main__":
    main()
