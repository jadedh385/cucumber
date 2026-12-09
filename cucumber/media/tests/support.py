"""Set-up shared by the U3.4a and U3.4b tests (U3.4a design §10, U3.4b §10).

Components and units are written straight into their tables as System, so a
recipe test doesn't depend on `add_named`. Keys are short and fixed here; the
made-up keys of `add_named` have their own tests.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta

import pytest
from django.contrib.auth.models import User
from django.db import transaction

from cucumber.core.dates import BANGKOK, bangkok_today
from cucumber.core.tests.rows import (
    as_int,
    as_system,
    fetch_all,
    fetch_one,
    insert,
    run,
)
from cucumber.core.tests.stock import restore_reference_rows
from cucumber.core.tests.trail import audit_mark, audit_rows_since
from cucumber.media.services import Line, Recipe, VersionSaved, save_version
from cucumber.references.lists import ListName
from cucumber.references.tests.support import switched_off

COMPONENTS = "media_components"
UNITS = "media_units"
VERSIONS = "media_recipe_versions"
LINES = "media_recipe_lines"
MEDIA_TABLES = [VERSIONS, LINES, COMPONENTS, UNITS]
COMMENTS = "media_comments"  # U3.4b; not in MEDIA_TABLES, which U3.4a's tests read

# key → label
STOCK_COMPONENTS = {
    "cmp_ba": "BA",
    "cmp_naa": "NAA",
    "cmp_sugar": "Sugar",
    "cmp_kinetin": "Kinetin",
}
STOCK_UNITS = {"unit_mg_l": "mg/L", "unit_g_l": "g/L"}
MG_L = "unit_mg_l"
G_L = "unit_g_l"

# The seven media codes before U3.4a (AC7), with label and state.
EXISTING_CODES = ["G001", "G002", "M001", "M002", "M003", "M004", "R001"]


def add_stock_items() -> None:
    """The components and units every recipe test picks from."""
    with as_system():
        for code, label in STOCK_COMPONENTS.items():
            insert(COMPONENTS, {"code": code, "label": label}, "code")
        for code, label in STOCK_UNITS.items():
            insert(UNITS, {"code": code, "label": label}, "code")


def is_committing(request: pytest.FixtureRequest) -> bool:
    """True for a `django_db(transaction=True)` test."""
    marker = request.node.get_closest_marker("django_db")
    return bool(marker and marker.kwargs.get("transaction"))


def restore_media_rows() -> None:
    """A committing test starts from a flushed database: the seeds the other
    tests use, `M003` (only `M001` comes back with them) and the stock items."""
    restore_reference_rows()
    with as_system():
        run(
            "INSERT INTO media_codes (code, label, active)"
            " VALUES ('M003', 'M003', true) ON CONFLICT DO NOTHING"
        )
    add_stock_items()


def switch_item_off(table: str, code: str) -> None:
    """Switch a component or unit off in set-up (an `archive` reason)."""
    switched_off(ListName(table), code)


def line(component: str, amount: str, unit: str = MG_L) -> Line:
    return Line(component, amount, unit)


def recipe(*lines: Line, base: str = "MS", ph: str = "5.8", note: str = "") -> Recipe:
    return Recipe(base_medium=base, target_ph=ph, note=note, lines=lines)


MS_WITH_BA = recipe(line("cmp_ba", "0.5"), line("cmp_sugar", "30", G_L))
OTHER_RECIPE = recipe(line("cmp_ba", "0.7"))  # differs from MS_WITH_BA


def first_version(by: User, code: str = "M003", made: Recipe = MS_WITH_BA) -> int:
    """Version 1 of `code`, saved through the service."""
    saved = save_version(by, code, made, reason="First recipe", based_on=None)
    return saved.version_no


def save_next(
    by: User,
    made: Recipe,
    *,
    code: str = "M003",
    based_on: int,
    reason: str = "Why",
    in_use_from: str | None = None,
) -> VersionSaved:
    return save_version(
        by, code, made, reason=reason, based_on=based_on, in_use_from=in_use_from
    )


def version_numbers(code: str) -> list[int]:
    return [
        as_int(row[0])
        for row in fetch_all(
            f"SELECT version_no FROM {VERSIONS} WHERE media_code = %s"  # noqa: S608
            " ORDER BY version_no",
            [code],
        )
    ]


def lines_of(code: str, version_no: int) -> list[tuple[object, ...]]:
    """(position, component, amount, unit) of one version, in order."""
    return fetch_all(
        f"SELECT l.position, l.component, l.amount, l.unit FROM {LINES} l"  # noqa: S608
        f" JOIN {VERSIONS} v ON v.id = l.version_id"
        " WHERE v.media_code = %s AND v.version_no = %s ORDER BY l.position",
        [code, version_no],
    )


def count(table: str) -> int:
    return as_int(fetch_one(f"SELECT count(*) FROM {table}")[0])  # noqa: S608


def table_rows() -> dict[str, list[tuple[object, ...]]]:
    return {
        table: fetch_all(f"SELECT * FROM {table} ORDER BY 1")  # noqa: S608
        for table in MEDIA_TABLES
    }


def in_use_dates(code: str) -> list[tuple[int, date]]:
    """(version_no, in_use_from) of each version of `code`, in number order."""
    return [
        (as_int(number), day)
        for number, day in fetch_all(
            f"SELECT version_no, in_use_from FROM {VERSIONS}"  # noqa: S608
            " WHERE media_code = %s ORDER BY version_no",
            [code],
        )
        if isinstance(day, date)
    ]


def days_back(days: int) -> date:
    """A Bangkok date `days` before today (plain arithmetic)."""
    return bangkok_today() - timedelta(days=days)


def dated_version(
    by: int, version_no: int, in_use_from: date, code: str = "M003"
) -> None:
    """U3.4b set-up: a version in use from `in_use_from` and saved at noon
    Bangkok that day, for dates the 7-day window refuses today. The in-order
    rule (which sets the save time) is off for the insert only, in a savepoint,
    so a refused insert still switches it back on."""
    saved_at = datetime.combine(in_use_from, time(12), tzinfo=BANGKOK)
    row = {
        "media_code": code,
        "version_no": version_no,
        "base_medium": f"MS {version_no}",
        "reason": "Why",
        "created_by": by,
        "created_at": saved_at,
        "in_use_from": in_use_from,
    }
    run_queued_checks()  # ALTER TABLE refuses while the table has any
    run(f"ALTER TABLE {VERSIONS} DISABLE TRIGGER {VERSIONS}_in_order")
    try:
        with transaction.atomic(), as_system():
            insert(VERSIONS, row)
            run_queued_checks()
    finally:
        run(f"ALTER TABLE {VERSIONS} ENABLE TRIGGER {VERSIONS}_in_order")


def run_queued_checks() -> None:
    """Run the deferred foreign-key checks a test's own transaction holds."""
    run("SET CONSTRAINTS ALL IMMEDIATE")
    run("SET CONSTRAINTS ALL DEFERRED")


@contextmanager
def nothing_written() -> Iterator[None]:
    """Inside, a save was refused: no media table changed, no audit row."""
    mark = audit_mark()
    before = table_rows()
    yield
    assert table_rows() == before, "a media table changed"
    assert audit_rows_since(mark) == [], "an audit row was written"
