"""Saving a media recipe as a new version (U3.4a design §4.1).

Steps, in order, nothing written before step 5:

1. `require(by, EDIT_MEDIA)`;
2. the inputs, tidied and parsed (text limits, amount and pH patterns);
3. the rules that need no database;
4. `database_refusals()` and `audited(by)`;
5. lock the media code, check it is on and that `based_on` is still the
   latest version (F1);
6. each row's component and unit active or carried over (F5), their rows
   locked so none is switched off before the commit; a save that changes
   nothing is refused (F11);
7. insert the version, then its lines.

`require` and `audited` are imported by name, so a test can replace them and
see that order (AC20).
"""

import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import Decimal

from django.contrib.auth.models import User

from cucumber.accounts.permissions import Permission, require
from cucumber.core.audit import audited
from cucumber.core.refusals import Refused, database_refusals, refuse
from cucumber.media.models import (
    AMOUNT_MAX,
    BASE_MEDIUM_MAX,
    NOTE_MAX,
    PH_MAX,
    REASON_MAX,
    MediaRecipeLine,
    MediaRecipeVersion,
)
from cucumber.references.labels import checked_text
from cucumber.references.lists import ListName, storable
from cucumber.references.models import MediaComponent, MediaUnit
from cucumber.references.services import locked

RECIPE_MAX_LINES = 30
AMOUNT_TEXT = re.compile(r"\d{1,6}(?:\.\d{1,4})?", re.ASCII)
PH_TEXT = re.compile(r"\d{1,2}(?:\.\d)?", re.ASCII)
VERSION_TEXT = re.compile(r"\d{1,18}", re.ASCII)


@dataclass(frozen=True)
class Line:
    """One recipe row, as posted: amount and unit still as typed."""

    component: str
    amount: str
    unit: str


@dataclass(frozen=True)
class Recipe:
    """What the person typed; the service tidies and checks it (step 2)."""

    base_medium: str
    target_ph: str
    note: str
    lines: tuple[Line, ...]


@dataclass(frozen=True)
class VersionSaved:
    media_code: str
    version_no: int


# A row as stored: component key, amount, unit key.
Row = tuple[str, Decimal, str]


@dataclass(frozen=True)
class Tidied:
    """A recipe after steps 2 and 3: trimmed, parsed, and the rules that need
    no database hold."""

    base_medium: str
    target_ph: Decimal | None
    note: str
    reason: str
    rows: tuple[Row, ...]


def save_version(
    by: User,
    media_code: str,
    recipe: Recipe,
    *,
    reason: str,
    based_on: str | int | None,
    in_use_from: str | None = None,
) -> VersionSaved:
    """Save `recipe` as the code's next version (AC2, AC4, AC5).

    `in_use_from` (U3.4b AC19) is the posted ISO date; None or "" is today.
    A first version always takes today. G2: accepted, not yet used."""
    require(by, Permission.EDIT_MEDIA)
    tidy = tidied(recipe, reason)
    with database_refusals(), audited(by):
        medium = locked(ListName.MEDIA_CODES, media_code)
        if not medium.active:
            raise refuse("media_code_off")
        latest = latest_version(medium.code)
        check_based_on(based_on, latest)
        latest_rows = saved_rows(latest)
        check_items(tidy.rows, latest_rows)
        check_changed(tidy, latest, latest_rows)
        version_no = (latest.version_no if latest else 0) + 1
        insert_version(by, medium.code, version_no, tidy)
    return VersionSaved(medium.code, version_no)


# ----------------------------------------------------- steps 2 and 3: no database


def tidied(recipe: Recipe, reason: str) -> Tidied:
    """Trim and parse what was typed, then check the rules that need no database."""
    base = checked_text(
        recipe.base_medium,
        max_length=BASE_MEDIUM_MAX,
        too_long="recipe_base_too_long",
        hidden="recipe_text_chars",
    )
    note = checked_text(
        recipe.note,
        max_length=NOTE_MAX,
        too_long="recipe_note_too_long",
        hidden="recipe_text_chars",
        newlines=True,
    )
    why = checked_text(
        reason,
        max_length=REASON_MAX,
        too_long="recipe_reason_too_long",
        hidden="recipe_text_chars",
    )
    if not why:
        raise refuse("recipe_reason_missing")
    rows = tuple(checked_row(index, line) for index, line in enumerate(recipe.lines))
    check_rows(base, rows, recipe.lines)
    return Tidied(base, checked_ph(recipe.target_ph), note, why, rows)


def check_rows(base: str, rows: tuple[Row, ...], lines: tuple[Line, ...]) -> None:
    """The rows as a whole: some recipe content, a cap, no component twice."""
    if not base and not lines:
        raise refuse("recipe_empty")
    if len(lines) > RECIPE_MAX_LINES:
        raise refuse("recipe_too_many_lines")
    seen: set[str] = set()
    for index, (component, _, _) in enumerate(rows):
        if component in seen:
            with at_row(index):
                raise refuse("recipe_component_repeated")
        seen.add(component)


@contextmanager
def at_row(index: int) -> Iterator[None]:
    """A refusal inside is about the recipe's row `index`."""
    try:
        yield
    except Refused as refusal:
        raise Refused(refusal.rule, refusal.message, row=index) from None


def checked_row(index: int, line: Line) -> Row:
    """One row: all three parts, the amount as an exact decimal above 0."""
    with at_row(index):
        if not (line.component and line.amount and line.unit):
            raise refuse("recipe_line_incomplete")
        return (line.component, checked_amount(line.amount), line.unit)


def checked_amount(text: str) -> Decimal:
    """Up to 6 digits and 4 decimals, ASCII only, above 0 and up to the limit.
    Never rounded: an extra decimal is refused (F12)."""
    if not AMOUNT_TEXT.fullmatch(text):
        raise refuse("recipe_amount_invalid")
    amount = Decimal(text)
    if not 0 < amount <= AMOUNT_MAX:
        raise refuse("recipe_amount_invalid")
    return amount


def checked_ph(text: str) -> Decimal | None:
    """Target pH: blank is none; else 0 to 14 with one decimal, ASCII only."""
    if not text:
        return None
    if not PH_TEXT.fullmatch(text):
        raise refuse("recipe_ph_invalid")
    value = Decimal(text)
    if value > PH_MAX:
        raise refuse("recipe_ph_invalid")
    return value


# --------------------------------------------------------- step 5: the database


def latest_version(media_code: str) -> MediaRecipeVersion | None:
    """The code's highest version, or None when it has none (F3)."""
    return (
        MediaRecipeVersion.objects.filter(media_code_id=media_code)
        .order_by("-version_no")
        .first()
    )


def saved_rows(version: MediaRecipeVersion | None) -> frozenset[Row]:
    """The rows of a saved version; none when there is no version."""
    if version is None:
        return frozenset()
    found = MediaRecipeLine.objects.filter(version_id=version.id)
    return frozenset(
        (component, amount, unit)
        for component, amount, unit in found.values_list(
            "component_id", "amount", "unit_id"
        )
    )


def check_based_on(
    based_on: str | int | None, latest: MediaRecipeVersion | None
) -> None:
    """F1: the page must have shown the latest version (`""` or None: none yet)."""
    posted = posted_version(based_on)
    current = latest.version_no if latest else None
    if posted != current:
        raise refuse("recipe_changed_meanwhile")


def posted_version(based_on: str | int | None) -> int | None:
    """The version the page showed; None for "no version yet". Text that is not
    a number is treated as a stale page, never a server error (§13.13)."""
    if based_on is None or based_on == "":
        return None
    if isinstance(based_on, int):
        return based_on
    if VERSION_TEXT.fullmatch(based_on):
        return int(based_on)
    raise refuse("recipe_changed_meanwhile")


def check_items(rows: tuple[Row, ...], latest_rows: frozenset[Row]) -> None:
    """F5: a new row's component and unit are on their lists and switched on.
    A row carried over unchanged from the latest version is not checked again."""
    fresh = [(index, row) for index, row in enumerate(rows) if row not in latest_rows]
    if not fresh:
        return
    components = active_by_key(MediaComponent, {row[0] for _, row in fresh})
    units = active_by_key(MediaUnit, {row[2] for _, row in fresh})
    for index, (component, _, unit) in fresh:
        with at_row(index):
            check_item(components, component)
            check_item(units, unit)


def active_by_key(
    model: type[MediaComponent] | type[MediaUnit], keys: set[str]
) -> dict[str, bool]:
    """Each key's state, its row locked until commit: a switch-off waits, or
    this waits for it. Locked in key order, so two saves can't deadlock."""
    found = (
        model.objects.select_for_update(no_key=True)
        .filter(code__in={key for key in keys if storable(key)})
        .order_by("code")
    )
    return dict(found.values_list("code", "active"))


def check_item(active: dict[str, bool], key: str) -> None:
    if key not in active:
        raise refuse("list_item_unknown")
    if not active[key]:
        raise refuse("recipe_item_off")


def check_changed(
    tidy: Tidied, latest: MediaRecipeVersion | None, latest_rows: frozenset[Row]
) -> None:
    """F11: a save that changes nothing is refused. Row order is not a change."""
    if latest is None:
        return
    same_text = (latest.base_medium, latest.target_ph, latest.note) == (
        tidy.base_medium,
        tidy.target_ph,
        tidy.note,
    )
    if same_text and latest_rows == frozenset(tidy.rows):
        raise refuse("recipe_nothing_changed")


def insert_version(by: User, media_code: str, version_no: int, tidy: Tidied) -> None:
    """Step 7: the version, then its lines in the order typed (one bulk insert)."""
    version = MediaRecipeVersion.objects.create(
        media_code_id=media_code,
        version_no=version_no,
        base_medium=tidy.base_medium,
        target_ph=tidy.target_ph,
        note=tidy.note,
        reason=tidy.reason,
        created_by=by,
    )
    MediaRecipeLine.objects.bulk_create(
        MediaRecipeLine(
            version=version,
            position=position,
            component_id=component,
            amount=amount,
            unit_id=unit,
        )
        for position, (component, amount, unit) in enumerate(tidy.rows, start=1)
    )
