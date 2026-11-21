"""Read the V.2 export and refuse what cannot be read (U1.10a design §4.1).

Only files: no database. Every problem is collected, so the Owner sees all of
them at once (AC1). A cell is refused, never skipped.
"""

import csv
import hashlib
import io
import re
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from cucumber.ids.formats import GENUS_CODE_LENGTH, SKU_PATTERN
from cucumber.plants.services import tidy_text
from cucumber.references.labels import has_hidden_character

MAX_FILE_BYTES = 5_000_000  # a bigger file is refused before parsing (§4.1)
MAX_ROWS = 5_000

INVENTORY = "Inventory.csv"
PLANTS = "product_plants.csv"
GENERA = "genus.csv"
HOYA = "consolidated_hoya_list.csv"
MAPPING = "mapping.toml"
CSV_FILES = (INVENTORY, PLANTS, GENERA, HOYA)

INVENTORY_HEADER_MARK = "No."  # the Inventory header is the first line starting so
COLUMNS = {
    INVENTORY: (
        "No.", "SKU", "Stage", "Batch", "Former Batch", "Initial Quantity",
        "Updated Quantity", "Contamination (Unit)", "Updated Date",
        "Media Current", "Staff",
    ),
    PLANTS: ("SKU", "Genus", "Cultivar", "Introduction Date", "Column 1"),
    GENERA: ("Genus", "Genus_Code"),
    HOYA: ("SKU", "Plant Name"),
}  # fmt: skip
STAGES = ("P0", "P1", "P2")
FORMULA_START = ("=", "+", "-", "@")  # a spreadsheet formula, refused (§4.1)
WHOLE_NUMBER = re.compile(r"[0-9]+")
DAY_MONTH_YEAR = re.compile(r"([0-9]{1,2})/([0-9]{1,2})/([0-9]{4})")
GENUS_CODE = re.compile(r"[A-Z]{3}")
# A Batch is written into the Intake note's repeat key, so it must read back (AC13).
BATCH = re.compile(r"[A-Za-z0-9]+")


@dataclass(frozen=True)
class ExportError:
    """One thing the export got wrong: file, row (1-based, as the sheet), column."""

    file: str
    row: int | None
    column: str | None
    words: str


class ExportRefused(Exception):
    """Every `ExportError` found, together (AC1), never just the first."""

    def __init__(self, errors: tuple[ExportError, ...]) -> None:
        super().__init__(f"{len(errors)} problems in the export")
        self.errors = errors


@dataclass(frozen=True)
class InventoryRow:
    no: int
    sku: str
    initial: int
    updated: int
    stage: str
    former_batch: str
    batch: str
    updated_date: date
    contamination: int
    media: str
    staff: str


@dataclass(frozen=True)
class PlantRow:
    row: int
    sku: str
    genus_word: str
    cultivar: str
    introduced: str
    column_1: str


@dataclass(frozen=True)
class GenusRow:
    code: str
    name: str


@dataclass(frozen=True)
class HoyaRow:
    row: int
    sku: str
    name: str


@dataclass(frozen=True)
class Merge:
    sku: str
    batches: tuple[str, ...]
    stage: str


@dataclass(frozen=True)
class Mapping:
    """The Owner's per-row decisions, from `mapping.toml` (design §4.1)."""

    earliest_date: date
    genus_names: dict[str, str]
    renames: dict[str, str]
    date_fixes: dict[int, date]
    merges: tuple[Merge, ...]
    seed_genera: frozenset[str]
    blank_media: str
    media_fixes: dict[str, str]  # V.2 medium -> a code on the app's list
    bought: frozenset[str]


@dataclass(frozen=True)
class Export:
    inventory: tuple[InventoryRow, ...]
    plants: tuple[PlantRow, ...]
    genera: tuple[GenusRow, ...]
    hoya: tuple[HoyaRow, ...]
    mapping: Mapping
    hashes: dict[str, str]  # file name -> SHA-256, for the report header


def label_of(file: str) -> str:
    """`Inventory.csv` -> `Inventory`, as the Owner names the sheets."""
    return file.removesuffix(".csv")


Cells = dict[str, str]


class _Reader:
    """Collects every error while the rows are read."""

    def __init__(self) -> None:
        self.errors: list[ExportError] = []

    def refuse(
        self, file: str, row: int | None, column: str | None, words: str
    ) -> None:
        self.errors.append(ExportError(file, row, column, words))

    def cell(
        self, file: str, row: int, cells: Cells, column: str, *, numeric: bool = False
    ) -> str | None:
        """The tidied cell, or None after recording why it is refused.

        A number cell may start with `+` or `-`: `number` then refuses it as
        not whole. Free text never may (a spreadsheet formula).
        """
        raw = cells.get(column, "")
        where = f"{label_of(file)} row {row}, {column}"
        if has_hidden_character(raw.strip()):
            self.refuse(
                file, row, column, f"{where}: has a hidden or control character."
            )
            return None
        value = tidy_text(raw)
        is_signed_number = numeric and WHOLE_NUMBER.fullmatch(value[1:])
        if value.startswith(FORMULA_START) and not is_signed_number:
            self.refuse(
                file,
                row,
                column,
                f'{where}: "{value}" starts with a formula character.',
            )
            return None
        return value

    def number(self, file: str, row: int, cells: Cells, column: str) -> int | None:
        value = self.cell(file, row, cells, column, numeric=True)
        if value is None:
            return None
        if value == "" and column != "Updated Quantity":
            return 0  # a blank Initial or Contamination is none
        if not WHOLE_NUMBER.fullmatch(value):
            where = f"{label_of(file)} row {row}, {column}"
            self.refuse(file, row, column, f'{where}: "{value}" is not a whole number.')
            return None
        return int(value)

    def sku(self, file: str, row: int, cells: Cells, codes: set[str]) -> str | None:
        value = self.cell(file, row, cells, "SKU")
        if value is None:
            return None
        where = f"{label_of(file)} row {row}, SKU"
        if not re.fullmatch(SKU_PATTERN, value):
            self.refuse(
                file, row, "SKU", f'{where}: "{value}" is not 3 capitals and a number.'
            )
            return None
        if value[:GENUS_CODE_LENGTH] not in codes:
            self.refuse(
                file, row, "SKU", f'{where}: "{value}" has a genus code not in genus.'
            )
            return None
        return value


# ------------------------------------------------------------------ files


def _read_bytes(folder: Path, name: str, reader: _Reader) -> bytes | None:
    path = folder / name
    if path.is_symlink():
        reader.refuse(name, None, None, f"{name}: is a link; copy the real file in.")
        return None
    if not path.is_file():
        reader.refuse(name, None, None, f"{name}: is missing from the export folder.")
        return None
    if path.stat().st_size > MAX_FILE_BYTES:
        reader.refuse(
            name, None, None, f"{label_of(name)}: over {MAX_FILE_BYTES:,} bytes."
        )
        return None
    return path.read_bytes()


def _table(name: str, data: bytes, reader: _Reader) -> list[tuple[int, Cells]] | None:
    """Each data row as (row number, cells by header), or None when refused."""
    try:
        text = data.decode("utf-8-sig")
        # newline="": only the CSV's own line ends split rows, not \x0b, \x85 ...
        lines = list(csv.reader(io.StringIO(text, newline="")))
    except (UnicodeDecodeError, csv.Error) as bad:
        reader.refuse(name, None, None, f"{label_of(name)}: cannot be read ({bad}).")
        return None
    is_header: Callable[[list[str]], bool] = (
        (lambda r: bool(r) and r[0].strip() == INVENTORY_HEADER_MARK)
        if name == INVENTORY
        else (lambda r: any(c.strip() for c in r))
    )
    start = next((i for i, line in enumerate(lines) if is_header(line)), None)
    if start is None:
        reader.refuse(name, None, None, f"{label_of(name)}: no header line.")
        return None
    header = [c.strip() for c in lines[start]]
    missing = [c for c in COLUMNS[name] if c not in header]
    for column in missing:
        reader.refuse(name, None, column, f'{label_of(name)}: no column "{column}".')
    body = lines[start + 1 :]
    if len(body) > MAX_ROWS:
        reader.refuse(name, None, None, f"{label_of(name)}: over {MAX_ROWS:,} rows.")
        return None
    if missing:
        return None
    return [
        (n, dict(zip(header, line, strict=False)))
        for n, line in enumerate(body, start=1)
        if any(c.strip() for c in line)
    ]


def read_export(folder: Path, today: date) -> Export:
    """Read the four CSVs and `mapping.toml`; `today` is the Bangkok date.

    Raises `ExportRefused` with every error found.
    """
    reader = _Reader()
    folder = folder.resolve()
    raw = {name: _read_bytes(folder, name, reader) for name in (*CSV_FILES, MAPPING)}
    mapping_bytes = raw[MAPPING]
    mapping = None if mapping_bytes is None else _mapping(mapping_bytes, reader)
    tables = {
        name: _table(name, data, reader)
        for name in CSV_FILES
        if (data := raw[name]) is not None
    }
    if reader.errors or mapping is None or None in tables.values():
        raise ExportRefused(tuple(reader.errors))
    genera = _genera(tables[GENERA] or [], reader)
    codes = {g.code for g in genera}
    plants = _plants(tables[PLANTS] or [], codes, reader)
    hoya = _hoya(tables[HOYA] or [], codes, reader)
    known = {p.sku for p in plants}
    inventory = _inventory(tables[INVENTORY] or [], known, mapping, today, reader)
    if reader.errors:
        raise ExportRefused(tuple(reader.errors))
    hashes = {
        name: hashlib.sha256(data or b"").hexdigest() for name, data in raw.items()
    }
    return Export(inventory, plants, genera, hoya, mapping, hashes)


# ---------------------------------------------------------------- mapping


def _mapping(data: bytes, reader: _Reader) -> Mapping | None:
    try:
        toml = tomllib.loads(data.decode("utf-8-sig"))
        limits, defaults = toml.get("limits", {}), toml.get("defaults", {})
        fixes = toml.get("media_fixes", {})
        genus_names = {str(k): str(v) for k, v in toml.get("genus_names", {}).items()}
        renames = {str(k): str(v) for k, v in toml.get("renames", {}).items()}
        if any(
            has_hidden_character(v) for v in (*genus_names.values(), *renames.values())
        ):
            raise ValueError("a name has a hidden or control character")
        return Mapping(
            earliest_date=_iso(limits["earliest_date"]),
            genus_names=genus_names,
            renames=renames,
            date_fixes={int(k): _iso(v) for k, v in toml.get("date_fixes", {}).items()},
            merges=tuple(
                Merge(
                    str(m["sku"]), tuple(str(b) for b in m["batches"]), str(m["stage"])
                )
                for m in toml.get("merges", [])
            ),
            seed_genera=frozenset(toml.get("seed_genera", {}).get("codes", [])),
            blank_media=str(defaults.get("blank_media", "")),
            media_fixes={str(k): str(v) for k, v in fixes.items()},
            bought=frozenset(defaults.get("bought", [])),
        )
    except KeyError as missing:
        reader.refuse(MAPPING, None, None, f"mapping.toml: no {missing}.")
    except (tomllib.TOMLDecodeError, TypeError, ValueError) as bad:
        reader.refuse(MAPPING, None, None, f"mapping.toml: {bad}.")
    return None


def _iso(value: object) -> date:
    return value if isinstance(value, date) else date.fromisoformat(str(value))


# ------------------------------------------------------------------- rows


def _genera(rows: list[tuple[int, Cells]], reader: _Reader) -> tuple[GenusRow, ...]:
    found: list[GenusRow] = []
    first: dict[str, int] = {}
    for n, cells in rows:
        code = reader.cell(GENERA, n, cells, "Genus_Code")
        name = reader.cell(GENERA, n, cells, "Genus")
        if code is not None and not GENUS_CODE.fullmatch(code):
            reader.refuse(
                GENERA, n, "Genus_Code", f'genus row {n}: "{code}" is not 3 capitals.'
            )
        elif code is not None and code in first:
            words = f'genus row {n}: "{code}" is also on row {first[code]}.'
            reader.refuse(GENERA, n, "Genus_Code", words)
        elif code is not None and name is not None:
            first[code] = n
            found.append(GenusRow(code, name))
    return tuple(found)


def _first_rows(file: str, rows: list[tuple[int, str]], reader: _Reader) -> None:
    """Refuse an SKU seen on an earlier row (design §6)."""
    seen: dict[str, int] = {}
    for n, sku in rows:
        if sku in seen:
            words = (
                f'{label_of(file)} row {n}, SKU: "{sku}" is also on row {seen[sku]}.'
            )
            reader.refuse(file, n, "SKU", words)
        seen.setdefault(sku, n)


def _plants(
    rows: list[tuple[int, Cells]], codes: set[str], reader: _Reader
) -> tuple[PlantRow, ...]:
    found = []
    for n, cells in rows:
        sku = reader.sku(PLANTS, n, cells, codes)
        values = [
            reader.cell(PLANTS, n, cells, c)
            for c in ("Genus", "Cultivar", "Introduction Date", "Column 1")
        ]
        if sku is not None and None not in values:
            genus_word, cultivar, introduced, column_1 = (str(v) for v in values)
            found.append(PlantRow(n, sku, genus_word, cultivar, introduced, column_1))
    _first_rows(PLANTS, [(p.row, p.sku) for p in found], reader)
    return tuple(found)


def _hoya(
    rows: list[tuple[int, Cells]], codes: set[str], reader: _Reader
) -> tuple[HoyaRow, ...]:
    found = []
    for n, cells in rows:
        sku = reader.sku(HOYA, n, cells, codes)
        name = reader.cell(HOYA, n, cells, "Plant Name")
        if sku is not None and name is not None:
            found.append(HoyaRow(n, sku, name))
    _first_rows(HOYA, [(h.row, h.sku) for h in found], reader)
    return tuple(found)


def _inventory(
    rows: list[tuple[int, Cells]],
    known: set[str],
    mapping: Mapping,
    today: date,
    reader: _Reader,
) -> tuple[InventoryRow, ...]:
    found: dict[int, InventoryRow] = {}
    for position, cells in rows:
        no_text = reader.cell(INVENTORY, position, cells, "No.")
        if no_text is None:  # refused, and not echoed
            continue
        if not WHOLE_NUMBER.fullmatch(no_text):
            words = f'Inventory: data line {position} has No. "{no_text}".'
            reader.refuse(INVENTORY, None, "No.", words)
            continue
        no = int(no_text)
        if no in found:
            reader.refuse(
                INVENTORY, no, "No.", f"Inventory row {no}: No. is used twice."
            )
            continue
        row = _inventory_row(no, cells, known, mapping, today, reader)
        if row is not None:
            found[no] = row
    return tuple(found.values())


def _inventory_row(
    no: int,
    cells: Cells,
    known: set[str],
    mapping: Mapping,
    today: date,
    reader: _Reader,
) -> InventoryRow | None:
    errors_before = len(reader.errors)
    sku = reader.cell(INVENTORY, no, cells, "SKU")
    if sku is not None and sku not in known:
        words = f'Inventory row {no}, SKU: "{sku}" is not in product_plants.'
        reader.refuse(INVENTORY, no, "SKU", words)
    stage = reader.cell(INVENTORY, no, cells, "Stage")
    if stage is not None and stage not in STAGES:
        words = f'Inventory row {no}, Stage: "{stage}" is not P0, P1 or P2.'
        reader.refuse(INVENTORY, no, "Stage", words)
    texts = {
        c: reader.cell(INVENTORY, no, cells, c)
        for c in ("Batch", "Former Batch", "Media Current", "Staff")
    }
    batch = texts["Batch"]
    if batch is not None and not BATCH.fullmatch(batch):
        words = (
            f'Inventory row {no}, Batch: "{batch}" must be letters and numbers only.'
        )
        reader.refuse(INVENTORY, no, "Batch", words)
    numbers = {
        c: reader.number(INVENTORY, no, cells, c)
        for c in ("Initial Quantity", "Updated Quantity", "Contamination (Unit)")
    }
    day = _day(no, cells, mapping, today, reader)
    if len(reader.errors) > errors_before or day is None:
        return None
    return InventoryRow(
        no=no,
        sku=str(sku),
        initial=numbers["Initial Quantity"] or 0,
        updated=numbers["Updated Quantity"] or 0,
        stage=str(stage),
        former_batch=texts["Former Batch"] or "",
        batch=texts["Batch"] or "",
        updated_date=day,
        contamination=numbers["Contamination (Unit)"] or 0,
        media=texts["Media Current"] or "",
        staff=texts["Staff"] or "",
    )


def _day(
    no: int, cells: Cells, mapping: Mapping, today: date, reader: _Reader
) -> date | None:
    """`d/m/y`, unless the mapping fixes the row; never future, never too early."""
    column = "Updated Date"
    text = reader.cell(INVENTORY, no, cells, column)
    if text is None:
        return None
    where = f"Inventory row {no}, {column}"
    day = mapping.date_fixes.get(no) or _day_month_year(text)
    if day is None:
        words = f'{where}: "{text}" is not d/m/y and has no fix in mapping.toml.'
        reader.refuse(INVENTORY, no, column, words)
        return None
    if day > today:
        reader.refuse(INVENTORY, no, column, f"{where}: {day} is in the future.")
        return None
    if day < mapping.earliest_date:
        words = f"{where}: {day} is before the first V.2 day ({mapping.earliest_date})."
        reader.refuse(INVENTORY, no, column, words)
        return None
    return day


def _day_month_year(text: str) -> date | None:
    match = DAY_MONTH_YEAR.fullmatch(text)
    if match is None:
        return None
    day, month, year = (int(part) for part in match.groups())
    try:
        return date(year, month, day)
    except ValueError:
        return None
