"""What the list pages show, built from the readers (U0.10b design §3, §4).

Presentation only: which fact goes in which cell of the kit's `Table` and
`Detail`. No rule lives here; the writers hold them.
"""

from dataclasses import dataclass

from django.urls import reverse
from django.utils.functional import Promise
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from cucumber.core.kit import Column, Detail, Empty, Fact, Row, Table
from cucumber.references.lists import LIST_RULES, Change, ListName
from cucumber.references.reading import FIXED, Item, all_items

# Every list, in the page's order (design §3): the enum's order.
TITLES: dict[ListName, Promise] = {
    ListName.STAGES: gettext_lazy("Stages"),
    ListName.MEDIA_CODES: gettext_lazy("Media"),
    ListName.LOCATIONS: gettext_lazy("Locations"),
    ListName.GENERA: gettext_lazy("Genera"),
    ListName.CONTAINER_TYPES: gettext_lazy("Container types"),
    ListName.SALE_CHANNELS: gettext_lazy("Sale channels"),
    ListName.MEDIA_COMPONENTS: gettext_lazy("Media components"),
    ListName.MEDIA_UNITS: gettext_lazy("Media units"),
    ListName.ACTIONS: gettext_lazy("Event actions"),
    ListName.COUNT_UNITS: gettext_lazy("Count units"),
}


@dataclass(frozen=True)
class Section:
    """One list on the Lists page: its heading, maybe Add, and its table."""

    name: ListName
    title: str
    is_fixed: bool
    add_url: str
    table: Table


def can(name: ListName, change: Change) -> bool:
    """Does this list take this change? Shows a form; the writer decides."""
    return change in LIST_RULES[name].allowed


def item_url(name: ListName, code: str, action: str = "") -> str:
    """`/lists/media_codes/M001/`, or one of its buttons' addresses."""
    url_name = f"list_item_{action}" if action else "list_item"
    return reverse(url_name, args=[name.value, code])


def label_title(name: ListName) -> str:
    return _("Name") if name is ListName.GENERA else _("Label")


def state_text(found: Item) -> str:
    return _("On") if found.active else _("Off")


def table_columns(name: ListName) -> tuple[Column, ...]:
    """A made key is not a column: staff see the label only (U3.4a F7)."""
    state = Column(_("State"))
    if name is ListName.STAGES:
        return (
            Column(_("Code"), is_main=True),
            Column(label_title(name)),
            Column(_("Subculture every")),
            state,
        )
    if LIST_RULES[name].key_made:
        return (Column(label_title(name), is_main=True), state)
    return (Column(_("Code"), is_main=True), Column(label_title(name)), state)


def row_cells(name: ListName, found: Item) -> tuple[str, ...]:
    if name is ListName.STAGES:
        every = (
            _("%(n)d days") % {"n": found.subculture_days}
            if found.subculture_days
            else "—"
        )
        return (found.code, found.label, every, state_text(found))
    if LIST_RULES[name].key_made:
        return (found.label, state_text(found))
    return (found.code, found.label, state_text(found))


def sections() -> list[Section]:
    return [section(name) for name in ListName]


def section(name: ListName) -> Section:
    """Code (main; a link but on a fixed list), Label and State per item."""
    is_fixed = name in FIXED
    add_url = (
        reverse("list_item_new", args=[name.value]) if can(name, Change.ADD) else ""
    )
    table = Table(
        columns=table_columns(name),
        rows=tuple(
            Row(
                cells=row_cells(name, found),
                href="" if is_fixed else item_url(name, found.code),
            )
            for found in all_items(name).values()
        ),
        empty=Empty(_("Nothing here yet."), _("Add") if add_url else "", add_url),
    )
    return Section(name, str(TITLES[name]), is_fixed, add_url, table)


def item_detail(name: ListName, found: Item) -> Detail:
    """An item's page: its label, then `M001 · Media`, then the facts.

    A made key is never shown (U3.4a F7): the line and the facts leave it out.
    """
    title = str(TITLES[name])
    if LIST_RULES[name].key_made:
        return Detail(
            title=found.label,
            line=title,
            facts=(Fact(_("List"), title), Fact(_("State"), state_text(found))),
        )
    return Detail(
        title=found.label,
        line=f"{found.code} · {title}",
        facts=(
            Fact(_("List"), title),
            Fact(_("Code"), found.code),
            Fact(_("State"), state_text(found)),
        ),
    )
