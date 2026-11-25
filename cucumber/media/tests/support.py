"""Set-up shared by the U3.4a tests (design §10).

Components and units are written straight into their tables as System, so a
recipe test doesn't depend on `add_named`. Keys are short and fixed here; the
made-up keys of `add_named` have their own tests.
"""

from collections.abc import Iterator
from contextlib import contextmanager

import pytest
from django.contrib.auth.models import User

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


def first_version(by: User, code: str = "M003", made: Recipe = MS_WITH_BA) -> int:
    """Version 1 of `code`, saved through the service."""
    saved = save_version(by, code, made, reason="First recipe", based_on=None)
    return saved.version_no


def save_next(
    by: User, made: Recipe, *, code: str = "M003", based_on: int, reason: str = "Why"
) -> VersionSaved:
    return save_version(by, code, made, reason=reason, based_on=based_on)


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


@contextmanager
def nothing_written() -> Iterator[None]:
    """Inside, a save was refused: no media table changed, no audit row."""
    mark = audit_mark()
    before = table_rows()
    yield
    assert table_rows() == before, "a media table changed"
    assert audit_rows_since(mark) == [], "an audit row was written"
