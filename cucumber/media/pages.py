"""What the media pages show, built from the readers (U3.4a design §5).

Presentation only: which fact goes in which cell, how an amount and a date read.
No rule lives here; the service holds them and the forms only read.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime

from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from cucumber.core.dates import BANGKOK, day_words
from cucumber.media.comments import CommentShown
from cucumber.media.forms import Posted, plain
from cucumber.media.reading import (
    Comparison,
    LineChange,
    LineChangeKind,
    MediumListed,
    ShownLine,
    Version,
    VersionListed,
)
from cucumber.references.lists import ListName
from cucumber.references.reading import Item, all_items


def saved_text(moment: datetime | None) -> str:
    """`25 Nov 2026`, the Bangkok day the version was saved (§13.12)."""
    if moment is None:
        return ""
    return day_words(timezone.localtime(moment, BANGKOK).date())


@dataclass(frozen=True)
class VersionRow:
    version: VersionListed
    in_use_from: str
    replaced_same_day: bool  # a later version took its day, so it was never in use
    saved: str
    href: str
    compare_href: str


def version_rows(
    versions: tuple[VersionListed, ...], hrefs: Mapping[int, tuple[str, str]]
) -> tuple[VersionRow, ...]:
    """`versions` newest first; `hrefs` is each one's page and compare address."""
    newer_dates = (None, *(each.in_use_from for each in versions))
    return tuple(
        VersionRow(
            version=each,
            in_use_from=day_words(each.in_use_from),
            replaced_same_day=each.in_use_from == newer,
            saved=saved_text(each.saved_at),
            href=hrefs[each.version_no][0],
            compare_href=hrefs[each.version_no][1],
        )
        for each, newer in zip(versions, newer_dates, strict=False)
    )


@dataclass(frozen=True)
class CommentRow:
    comment: CommentShown
    posted: str  # `28 Nov 2026 14:05`, Bangkok


def comment_rows(comments: Iterable[CommentShown]) -> tuple[CommentRow, ...]:
    return tuple(CommentRow(each, moment_text(each.posted_at)) for each in comments)


def moment_text(moment: datetime) -> str:
    local = timezone.localtime(moment, BANGKOK)
    return f"{day_words(local.date())} {local:%H:%M}"


@dataclass(frozen=True)
class MediumRow:
    code: str
    label: str
    state: str  # "On" or "Off"
    version_text: str  # "Version 3" or "No recipe yet"
    saved: str
    href: str


def overview_rows(
    media: tuple[MediumListed, ...], version_url: dict[str, str]
) -> tuple[MediumRow, ...]:
    return tuple(
        MediumRow(
            code=each.code,
            label=each.label,
            state=_("On") if each.active else _("Off"),
            version_text=(
                _("Version %(n)s") % {"n": each.version_no}
                if each.version_no is not None
                else _("No recipe yet")
            ),
            saved=saved_text(each.saved_at),
            href=version_url[each.code],
        )
        for each in media
    )


@dataclass(frozen=True)
class LineRow:
    component: str  # the label, for reading
    amount: str
    unit: str  # the label


def recipe_rows(version: Version) -> tuple[LineRow, ...]:
    return tuple(line_row(line) for line in version.lines)


def line_row(line: ShownLine) -> LineRow:
    return LineRow(line.component_label, plain(line.amount), line.unit_label)


@dataclass(frozen=True)
class ChangeRow:
    component: str
    change: str  # "Added", "Removed" or "Changed": in words, not by colour
    before: str  # "0.5 mg/L", or "" when added
    after: str  # "1 mg/L", or "" when removed


KIND_WORDS = {
    LineChangeKind.ADDED: gettext_lazy("Added"),
    LineChangeKind.REMOVED: gettext_lazy("Removed"),
    LineChangeKind.CHANGED: gettext_lazy("Changed"),
}


@dataclass(frozen=True)
class DetailRow:
    name: str
    before: str  # "" when there was none
    after: str


def detail_rows(old: Version, new: Version, found: Comparison) -> tuple[DetailRow, ...]:
    """The base medium, target pH and note that changed, before and after."""

    def ph(version: Version) -> str:
        return "" if version.target_ph is None else str(version.target_ph)

    details = (
        (
            found.base_medium_changed,
            DetailRow(_("Base medium"), old.base_medium, new.base_medium),
        ),
        (found.target_ph_changed, DetailRow(_("Target pH"), ph(old), ph(new))),
        (found.note_changed, DetailRow(_("Note"), old.note, new.note)),
    )
    return tuple(row for changed, row in details if changed)


def change_rows(found: Comparison) -> tuple[ChangeRow, ...]:
    return tuple(change_row(each) for each in found.lines)


def change_row(each: LineChange) -> ChangeRow:
    def text(line: ShownLine | None) -> str:
        return "" if line is None else f"{plain(line.amount)} {line.unit_label}"

    name = each.before or each.after
    label = name.component_label if name else each.component
    return ChangeRow(
        label, str(KIND_WORDS[each.kind]), text(each.before), text(each.after)
    )


@dataclass(frozen=True)
class OptionRow:
    value: str
    label: str
    selected: bool


@dataclass(frozen=True)
class EditRow:
    index: int
    number: int  # as shown, and as a row error names it
    component_options: tuple[OptionRow, ...]
    amount: str
    unit_options: tuple[OptionRow, ...]


def choices(items: dict[str, Item], chosen: str) -> tuple[OptionRow, ...]:
    """The active items of a media list, with the chosen one kept and marked
    when it is switched off, so an old row still reads as it was (§5)."""
    options = [OptionRow("", "", selected=chosen == "")]
    options += [
        OptionRow(found.code, found.label, found.code == chosen)
        for found in items.values()
        if found.active
    ]
    kept = items.get(chosen)
    if kept and not kept.active:
        label = _("%(label)s (off)") % {"label": kept.label}
        options.append(OptionRow(chosen, label, True))
    elif chosen and not kept:
        options.append(OptionRow(chosen, chosen, True))
    return tuple(options)


def edit_rows(posted: Posted) -> tuple[EditRow, ...]:
    """The rows with their dropdowns; each list is read once, not once a row."""
    components = all_items(ListName.MEDIA_COMPONENTS)
    units = all_items(ListName.MEDIA_UNITS)
    return tuple(
        EditRow(
            index=index,
            number=index + 1,
            component_options=choices(components, row.component),
            amount=row.amount,
            unit_options=choices(units, row.unit),
        )
        for index, row in enumerate(posted.rows)
    )
