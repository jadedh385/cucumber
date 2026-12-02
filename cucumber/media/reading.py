"""Reading media recipes (U3.4a design §4.2). No writes.

"Current" is a code's highest version number (F3). `compare` is a pure
function of two versions, so the compare page and its tests need no database.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from django.db.models import OuterRef, Subquery

from cucumber.media.models import MediaComment, MediaRecipeLine, MediaRecipeVersion
from cucumber.references.models import MediaCode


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
    in_use_from: date  # U3.4b AC19
    lines: tuple[ShownLine, ...]  # in the order typed


@dataclass(frozen=True)
class VersionListed:
    version_no: int
    saved_at: datetime
    saved_by: str
    reason: str
    in_use_from: date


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


def staff_name(row: MediaRecipeVersion | MediaComment) -> str:
    """The name staff see; an anonymised author is `Former staff #<id>` (F13)."""
    author = row.created_by
    return author.first_name or author.email


def newest(field: str) -> Subquery:
    """One field of a code's newest version, as a subquery, so the overview is
    one query."""
    newest_first = MediaRecipeVersion.objects.filter(
        media_code_id=OuterRef("code")
    ).order_by("-version_no")
    return Subquery(newest_first.values(field)[:1])


def media_overview() -> tuple[MediumListed, ...]:
    """Every media code by code, with its current version (one query)."""
    found = (
        MediaCode.objects.order_by("code")
        .annotate(version_no=newest("version_no"), saved_at=newest("created_at"))
        .values_list("code", "label", "active", "version_no", "saved_at")
    )
    return tuple(MediumListed(*row) for row in found)


def current_recipe(media_code: str) -> Version | None:
    """The code's newest version, or None when it has none."""
    latest = (
        MediaRecipeVersion.objects.filter(media_code_id=media_code)
        .select_related("created_by")
        .order_by("-version_no")
        .first()
    )
    return None if latest is None else shown(latest)


def recipe_of(media_code: str, version_no: int) -> Version | None:
    """One version, or None when the code has no such version."""
    found = (
        MediaRecipeVersion.objects.filter(
            media_code_id=media_code, version_no=version_no
        )
        .select_related("created_by")
        .first()
    )
    return None if found is None else shown(found)


def versions_of(media_code: str) -> tuple[VersionListed, ...]:
    """The code's versions, newest first."""
    found = (
        MediaRecipeVersion.objects.filter(media_code_id=media_code)
        .select_related("created_by")
        .order_by("-version_no")
    )
    return tuple(
        VersionListed(
            version_no=each.version_no,
            saved_at=each.created_at,
            saved_by=staff_name(each),
            reason=each.reason,
            in_use_from=each.in_use_from,
        )
        for each in found
    )


def shown(version: MediaRecipeVersion) -> Version:
    """A saved version with its rows, in the order typed, labels attached."""
    rows = (
        MediaRecipeLine.objects.filter(version_id=version.id)
        .select_related("component", "unit")
        .order_by("position")
    )
    return Version(
        media_code=version.media_code_id,
        version_no=version.version_no,
        base_medium=version.base_medium,
        target_ph=version.target_ph,
        note=version.note,
        reason=version.reason,
        saved_at=version.created_at,
        saved_by=staff_name(version),
        in_use_from=version.in_use_from,
        lines=tuple(shown_line(row) for row in rows),
    )


def shown_line(row: MediaRecipeLine) -> ShownLine:
    return ShownLine(
        component=row.component_id,
        component_label=row.component.label,
        amount=row.amount,
        unit=row.unit_id,
        unit_label=row.unit.label,
    )


def version_in_use(versions: Iterable[tuple[int, date]], on: date) -> int | None:
    """U3.4b F2: of `(version_no, in_use_from)` pairs, the highest number whose
    date is on or before `on`; None before the first. Pure."""
    return max((number for number, since in versions if since <= on), default=None)


def compare(old: Version, new: Version) -> Comparison:
    """What changed from `old` to `new` (AC3). Row order is not a change."""
    before = {line.component: line for line in old.lines}
    after = {line.component: line for line in new.lines}
    return Comparison(
        base_medium_changed=old.base_medium != new.base_medium,
        target_ph_changed=old.target_ph != new.target_ph,
        note_changed=old.note != new.note,
        lines=tuple(
            line_change(component, before.get(component), after.get(component))
            for component in sorted(before.keys() | after.keys())
            if line_changed(before.get(component), after.get(component))
        ),
    )


def line_changed(old: ShownLine | None, new: ShownLine | None) -> bool:
    """A row added, removed, or with another amount or unit."""
    if old is None or new is None:
        return True
    return (old.amount, old.unit) != (new.amount, new.unit)


def line_change(
    component: str, old: ShownLine | None, new: ShownLine | None
) -> LineChange:
    if old is None:
        return LineChange(component, LineChangeKind.ADDED, None, new)
    if new is None:
        return LineChange(component, LineChangeKind.REMOVED, old, None)
    return LineChange(component, LineChangeKind.CHANGED, old, new)
