"""Reading media recipes (U3.4a design §4.2). No writes.

"Current" is a code's highest version number (F3). `compare` is a pure
function of two versions, so the compare page and its tests need no database.
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum


@dataclass(frozen=True)
class ShownLine:
    component: str  # the key
    component_label: str
    amount: Decimal
    unit: str  # the key
    unit_label: str


@dataclass(frozen=True)
class Version:
    media_code: str
    version_no: int
    base_medium: str
    target_ph: Decimal | None
    note: str
    reason: str
    saved_at: datetime
    saved_by: str  # the name staff see; "Former staff #12" once anonymised (F13)
    lines: tuple[ShownLine, ...]  # in the order typed


@dataclass(frozen=True)
class VersionListed:
    version_no: int
    saved_at: datetime
    saved_by: str
    reason: str


@dataclass(frozen=True)
class MediumListed:
    code: str
    label: str
    active: bool
    version_no: int | None  # None: "No recipe yet"
    saved_at: datetime | None


class LineChangeKind(StrEnum):
    ADDED = "added"
    REMOVED = "removed"
    CHANGED = "changed"  # the amount or the unit


@dataclass(frozen=True)
class LineChange:
    component: str
    kind: LineChangeKind
    before: ShownLine | None
    after: ShownLine | None


@dataclass(frozen=True)
class Comparison:
    base_medium_changed: bool
    target_ph_changed: bool
    note_changed: bool
    lines: tuple[LineChange, ...]  # changed rows only, by component


def media_overview() -> tuple[MediumListed, ...]:
    """Every media code by code, with its current version (one query)."""
    raise NotImplementedError("U3.4a G3")


def current_recipe(media_code: str) -> Version | None:
    """The code's newest version, or None when it has none."""
    raise NotImplementedError("U3.4a G3")


def recipe_of(media_code: str, version_no: int) -> Version | None:
    """One version, or None when the code has no such version."""
    raise NotImplementedError("U3.4a G3")


def versions_of(media_code: str) -> tuple[VersionListed, ...]:
    """The code's versions, newest first."""
    raise NotImplementedError("U3.4a G3")


def compare(old: Version, new: Version) -> Comparison:
    """What changed from `old` to `new` (AC3). Row order is not a change."""
    raise NotImplementedError("U3.4a G3")
