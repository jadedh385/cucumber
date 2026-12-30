"""What the plant pages show, built from the services' data (U1.1 design §3, §5).

Presentation only: which fact goes in which cell of the kit's `Table` and
`Detail`. No rule lives here; the services hold them.
"""

from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlencode

from django.contrib.auth.models import User
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from cucumber.batches.availability import SellableDetail
from cucumber.core.kit import Column, Detail, Empty, Fact, Row, Table
from cucumber.ids.formats import plant_id
from cucumber.plants.availability_pages import list_cell
from cucumber.plants.lifecycle import (
    Move,
    Outcome,
    StatusChange,
    preview_sku,
    target_of,
)
from cucumber.plants.models import (
    Plant,
    PlantSource,
    PlantStatus,
    PlantStatusChange,
    Sku,
)
from cucumber.plants.names import genus_word_fix
from cucumber.plants.search import LISTED_STATUSES, Hit
from cucumber.plants.services import GENUS_RECLASSIFIED, former_skus
from cucumber.references.models import Genus

WHEN_FORMAT = "%Y-%m-%d %H:%M"


def label_of(plant: Plant) -> str:
    """The SKU, else the `PLT` number (SOP principle 3)."""
    return plant.sku_id or plant_id(plant.pk)


def plant_url(plant_pk: int, action: str = "") -> str:
    return reverse("plant_edit" if action == "edit" else "plant", args=[plant_pk])


def status_text(plant: Plant) -> str:
    return str(PlantStatus(plant.status).label)


def who_text(account: User) -> str:
    return account.first_name or account.email


def register_link(typed: str, genus_code: str | None) -> str:
    """`/plants/new/?name=…&genus=…`: the typed text with its genus taken off."""
    name = typed.strip()
    if genus_code:
        genus = Genus.objects.get(pk=genus_code)
        name = genus_word_fix(genus.name, name) or ""
    query = {"name": name, **({"genus": genus_code} if genus_code else {})}
    return f"{reverse('plant_new')}?{urlencode(query)}"


def hit_note(hit: Hit) -> str:
    return _("Close match") if hit.close else hit.reason


def plants_table(
    hits: list[Hit], empty: Empty, available: dict[int, SellableDetail]
) -> Table:
    """Label (main, a link), Genus, Name, Status, why it matched if it did, and
    Available (U5.2 Q2 a, always last)."""
    with_note = any(hit_note(hit) for hit in hits)
    columns = (
        Column(_("Label"), is_main=True),
        Column(_("Genus")),
        Column(_("Name")),
        Column(_("Status")),
        *((Column(_("Match")),) if with_note else ()),
        Column(_("Available")),
    )
    rows = tuple(
        Row(
            cells=(
                label_of(hit.plant),
                hit.plant.genus.name,
                hit.plant.full_name,
                status_text(hit.plant),
                *((hit_note(hit),) if with_note else ()),
                list_cell(available[hit.plant.pk]),
            ),
            href=plant_url(hit.plant.pk),
        )
        for hit in hits
    )
    return Table(columns=columns, rows=rows, empty=empty)


def list_query(typed: str, status: PlantStatus | None) -> str:
    """The Plants page's query string for this search and filter."""
    asked = {"q": typed, "status": status or ""}
    return urlencode({key: value for key, value in asked.items() if value})


def status_filters(
    typed: str, picked: PlantStatus | None
) -> list[tuple[str, str, bool]]:
    """(label, href, is picked) for each filter; the picked one's link clears it."""
    return [
        (
            str(status.label),
            "?" + list_query(typed, None if status == picked else status),
            status == picked,
        )
        for status in LISTED_STATUSES
    ]


def nothing_found(
    typed: str,
    genus_code: str | None,
    may_register: bool,
    status: PlantStatus | None,
) -> Empty:
    words = {"typed": typed, "status": status.label if status else ""}
    if typed.strip():
        message = (
            _("No %(status)s plant matches %(typed)s.")
            if status
            else _("No plant matches %(typed)s.")
        ) % words
    else:
        message = (
            _("No %(status)s plants yet.")
            if status
            else _("No Collection or Portfolio plants yet.")
        ) % words
    if not may_register:
        return Empty(message)
    link = register_link(typed, genus_code) if typed.strip() else reverse("plant_new")
    return Empty(message, _("Register a plant"), link)


def when_text(moment: datetime) -> str:
    return timezone.localtime(moment).strftime(WHEN_FORMAT)


def promoted_fact(plant: Plant) -> list[Fact]:
    """ "Promoted by" from the latest move into Portfolio, if there is one (§6.2)."""
    row = (
        PlantStatusChange.objects.filter(
            plant_id=plant.pk, to_status=PlantStatus.PORTFOLIO
        )
        .exclude(from_status=PlantStatus.PORTFOLIO)
        .select_related("changed_by")
        .order_by("-changed_at", "-id")
        .first()
    )
    if row is None:
        return []
    return [
        Fact(
            _("Promoted by"),
            f"{who_text(row.changed_by)}, {when_text(row.changed_at)}",
        )
    ]


def history_move(row: PlantStatusChange) -> str:
    if row.from_status == row.to_status and row.reason == GENUS_RECLASSIFIED:
        return _("Genus reclassified")
    return f"{PlantStatus(row.from_status).label} → {PlantStatus(row.to_status).label}"


def status_history(plant: Plant) -> Table | None:
    """Every move of the plant, newest first; None when it has none (§6.2)."""
    changes = (
        PlantStatusChange.objects.filter(plant_id=plant.pk)
        .select_related("changed_by")
        .order_by("-changed_at", "-id")
    )
    rows = tuple(
        Row(
            cells=(
                when_text(row.changed_at),
                history_move(row),
                _("%(sku)s assigned") % {"sku": row.sku_assigned}
                if row.sku_assigned
                else "—",
                who_text(row.changed_by),
                row.reason or "—",
            ),
            href="",
        )
        for row in changes
    )
    if not rows:
        return None
    columns = (
        Column(_("When"), is_main=True),
        Column(_("Change")),
        Column(_("SKU")),
        Column(_("Who")),
        Column(_("Reason")),
    )
    return Table(columns=columns, rows=rows, empty=Empty(""))


# Button text, and whether the move gets the quiet danger style (§5.1).
BUTTONS = {
    Move.PROMOTE: (gettext_lazy("Promote"), False),
    Move.DEMOTE: (gettext_lazy("Demote"), False),
    Move.BRING_BACK: (gettext_lazy("Bring back"), False),
    Move.RETIRE: (gettext_lazy("Retire"), True),
    Move.VOID: (gettext_lazy("Void"), True),
}


@dataclass(frozen=True)
class MoveButton:
    label: str
    url: str
    is_danger: bool


def move_buttons(plant: Plant, moves: tuple[Move, ...]) -> list[MoveButton]:
    return [
        MoveButton(
            str(BUTTONS[move][0]),
            reverse("plant_move", args=[plant.pk, move]),
            BUTTONS[move][1],
        )
        for move in moves
    ]


@dataclass(frozen=True)
class MovePage:
    heading: str
    says: str


def move_page(plant: Plant, move: Move) -> MovePage:
    """What a confirm page says will happen (§5.2)."""
    label = label_of(plant)
    name = f"{plant.genus.name} {plant.full_name}"
    if move is Move.PROMOTE:
        sku = preview_sku(plant)
        words = (
            _("%(name)s keeps %(sku)s in the Portfolio.")
            if plant.sku_id
            else _("%(name)s will be %(sku)s in the Portfolio.")
        )
        return MovePage(_("Promote to Portfolio"), words % {"name": name, "sku": sku})
    if move is Move.DEMOTE:
        says = _("%(label)s goes back to Collection. It keeps its SKU.")
        return MovePage(_("Demote to Collection"), says % {"label": label})
    if move is Move.RETIRE:
        says = _("%(label)s is retired. It keeps its name, number and SKU.")
        return MovePage(
            _("Retire %(label)s") % {"label": label}, says % {"label": label}
        )
    if move is Move.BRING_BACK:
        says = _("%(label)s comes back as %(status)s.")
        status = PlantStatus(target_of(plant, move)).label
        return MovePage(
            _("Bring back %(label)s") % {"label": label},
            says % {"label": label, "status": status},
        )
    says = _(
        "%(label)s is voided: entered in error."
        " Its name is free again; its number stays."
    )
    return MovePage(_("Void %(label)s") % {"label": label}, says % {"label": label})


def done_message(outcome: Outcome, change: StatusChange) -> str:
    """What the plant page says after a move (§8)."""
    plant = outcome.plant
    words = {"label": label_of(plant), "status": status_text(plant)}
    if change.move is Move.PROMOTE:
        taken = change.previewed_sku
        # The shown number comes back in a form field: say "taken" only for a real SKU.
        if (
            outcome.sku_issued
            and taken != outcome.sku_issued
            and Sku.objects.filter(pk=taken).exists()
        ):
            words["taken"] = taken
            return (
                _("%(label)s promoted to Portfolio (%(taken)s was taken meanwhile).")
                % words
            )
        return _("%(label)s promoted to Portfolio.") % words
    return {
        Move.DEMOTE: _("%(label)s demoted to Collection."),
        Move.RETIRE: _("%(label)s retired."),
        Move.BRING_BACK: _("%(label)s brought back as %(status)s."),
        Move.VOID: _("%(label)s voided."),
    }[change.move] % words


def plant_detail(plant: Plant, show_zoho: bool) -> Detail:
    """The plant page (AC13): title, label and status, then the facts."""
    registered_by = plant.created_by
    when = timezone.localtime(plant.created_at).strftime(WHEN_FORMAT)
    former = former_skus(plant.pk)
    source = PlantSource(plant.source).label if plant.source else _("Not said")
    facts = [
        Fact(_("Plant number"), plant_id(plant.pk)),
        Fact(_("SKU"), plant.sku_id or _("None yet")),
        *([Fact(_("Former SKUs"), ", ".join(former))] if former else []),
        Fact(_("Genus"), plant.genus.name),
        Fact(_("Name"), plant.full_name),
        Fact(_("Status"), status_text(plant)),
        *promoted_fact(plant),
        Fact(_("Source"), str(source)),
        Fact(_("Seller or source note"), plant.source_note or "—"),
        Fact(_("Notes"), plant.notes or "—"),
        Fact(_("Registered by"), who_text(registered_by)),
        Fact(_("Registered"), when),
    ]
    if show_zoho:
        facts.append(Fact(_("Zoho reference"), plant.zoho_ref or "—"))
    return Detail(
        title=f"{plant.genus.name} {plant.full_name}",
        line=f"{label_of(plant)} · {status_text(plant)}",
        facts=tuple(facts),
    )
