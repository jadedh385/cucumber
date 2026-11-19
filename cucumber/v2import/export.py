"""Read the V.2 export and refuse what cannot be read (U1.10a design §4.1)."""

from dataclasses import dataclass
from datetime import date
from pathlib import Path

NOT_BUILT = "U1.10a G3"
MAX_FILE_BYTES = 5_000_000  # a bigger file is refused before parsing (§4.1)
MAX_ROWS = 5_000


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
class Export:
    inventory: tuple[InventoryRow, ...]
    plants: tuple[PlantRow, ...]
    genera: tuple[GenusRow, ...]
    hoya: tuple[HoyaRow, ...]
    mapping: dict[str, object]  # mapping.toml as read (design §4.1)
    hashes: dict[str, str]  # file name -> SHA-256, for the report header


def read_export(folder: Path, today: date) -> Export:
    """Read the four CSVs and `mapping.toml`; `today` is the Bangkok date.

    Raises `ExportRefused` with all errors, or a plain `ExportRefused` for a
    missing file, a symlink, an oversize file or too many rows.
    """
    raise NotImplementedError(NOT_BUILT)
