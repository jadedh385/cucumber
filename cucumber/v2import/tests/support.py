"""What the U1.10a tests share: the made-up export, one-cell edits, seed rows.

The fixture folder holds made-up SKUs, names and counts only (the repo is
public). Tests copy it into `tmp_path` and change one cell to prove one
refusal, so a test says exactly what it breaks.
"""

import csv
import dataclasses
import shutil
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from django.contrib.auth.models import User

from cucumber.core.tests.rows import as_system, fetch_one, run
from cucumber.core.tests.stock import make_staff, restore_reference_rows
from cucumber.v2import import load
from cucumber.v2import.export import Export, ExportRefused, read_export
from cucumber.v2import.plan import Plan

FIXTURE = Path(__file__).parent / "fixtures" / "export"
TODAY = date(2026, 11, 19)
INVENTORY = "Inventory.csv"
PLANTS = "product_plants.csv"
GENERA = "genus.csv"
HOYA = "consolidated_hoya_list.csv"
MAPPING = "mapping.toml"

# What the fixture holds (see fixtures/export): rows read, and the totals.
INVENTORY_ROWS = 23
PLANT_ROWS = 14
HOYA_ROWS = 3
LOADED_BATCHES = 12  # 13 groups, ALC001's ends at 0 and is skipped
V2_TOTALS = {  # latest V.2 quantity per SKU, summed over its loaded groups
    "PHL001": 10,
    "PHL002": 24,
    "PHL003": 6,
    "ALC002": 15,
    "MON001": 4,
    "MON002": 3,
    "PGC001": 9,
    "PGC002": 0,
    "PGC003": 2,
    "ANT001": 8,
    "WWS001": 7,
}


def export_copy(tmp_path: Path) -> Path:
    """A fresh copy of the fixture export, ready to edit."""
    folder = tmp_path / "export"
    shutil.copytree(FIXTURE, folder)
    return folder


def _header_index(rows: list[list[str]]) -> int:
    return next(i for i, r in enumerate(rows) if any(cell.strip() for cell in r))


def set_cell(folder: Path, file: str, key: str, column: str, value: str) -> None:
    """Change one cell of the row whose first cell is `key` (Inventory: `No.`).

    For `product_plants` and the Hoya list the key is the SKU.
    """
    path = folder / file
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    head = _header_index(rows)
    col = rows[head].index(column)
    key_col = rows[head].index("No.") if "No." in rows[head] else 0
    hits = [r for r in rows[head + 1 :] if r[key_col] == key]
    assert hits, f"no row {key!r} in {file}"
    hits[0][col] = value
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows(rows)


def drop_column(folder: Path, file: str, column: str) -> None:
    path = folder / file
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    col = rows[_header_index(rows)].index(column)
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows([r[:col] + r[col + 1 :] for r in rows])


def append_row(folder: Path, file: str, row: list[str]) -> None:
    with (folder / file).open("a", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerow(row)


def edit_mapping(folder: Path, old: str, new: str) -> None:
    path = folder / MAPPING
    text = path.read_text()
    assert old in text, f"{old!r} not in mapping.toml"
    path.write_text(text.replace(old, new))


def read_ok(folder: Path) -> Export:
    return read_export(folder, TODAY)


def errors_of(folder: Path) -> list[tuple[str, int | None, str | None, str]]:
    """Every (file, row, column, words) the read refused with."""
    try:
        read_export(folder, TODAY)
    except ExportRefused as refused:
        return [(e.file, e.row, e.column, e.words) for e in refused.errors]
    raise AssertionError("the export was read without a refusal")


# ------------------------------------------------------------ the database


def ready_database() -> None:
    """The reference rows every production database has (design §1), and no more.

    The committing tests are emptied afterwards, so each puts back its own.
    The genera the export needs beyond HYA, PHL and ALC are *not* here: the
    importer adds them (F6). `plants_add` stays off, as in production (AC17).
    """
    restore_reference_rows()
    with as_system():
        run("""
            INSERT INTO genera (code, name, active)
                VALUES ('HYA', 'Hoya', true), ('ALC', 'Alocasia', true)
                ON CONFLICT DO NOTHING;
            INSERT INTO stages (code, label, sort_order, active)
                VALUES ('P0', 'P0', 1, true) ON CONFLICT DO NOTHING;
            INSERT INTO media_codes (code, label, active)
                VALUES ('M002', 'M002', true), ('M003', 'M003', true),
                       ('M004', 'M004', true), ('G001', 'G001', true)
                ON CONFLICT DO NOTHING;
            INSERT INTO container_types (code, label, active)
                VALUES ('flask_250ml', '250 ml flask', true),
                       ('disposable_cup', 'Disposable cup', true)
                ON CONFLICT DO NOTHING;
        """)


def import_admin() -> User:
    return make_staff("importer", "admin")


def count_of(table: str) -> int:
    value = fetch_one(f"SELECT count(*) FROM {table}")[0]  # noqa: S608 (test names)
    assert isinstance(value, int)
    return value


def make_totals_differ(monkeypatch: pytest.MonkeyPatch) -> None:
    """Plan one batch with one more V.2 plant than it will load (a totals mismatch).

    No export row does this since the Intake-then-Count rule: the check is a
    safety net, so the tests reach it by changing the plan.
    """
    real = load.make_plan

    def plan_with_a_gap(*args: Any, **kwargs: Any) -> Plan:
        plan = real(*args, **kwargs)
        first, *rest = plan.batches
        bumped = dataclasses.replace(first, v2_latest=first.v2_latest + 1)
        return dataclasses.replace(plan, batches=(bumped, *rest))

    monkeypatch.setattr(load, "make_plan", plan_with_a_gap)
