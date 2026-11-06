"""What the plant pages show, built from the services' data (U1.1 design §3, §5).

Presentation only: which fact goes in which cell of the kit's `Table` and
`Detail`. No rule lives here; the services hold them.
"""

from urllib.parse import urlencode

from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _

from cucumber.core.kit import Column, Detail, Empty, Fact, Row, Table
from cucumber.ids.formats import plant_id
from cucumber.plants.models import Plant, PlantSource, PlantStatus
from cucumber.plants.names import genus_word_fix
from cucumber.plants.search import Hit
from cucumber.plants.services import former_skus
from cucumber.references.models import Genus

WHEN_FORMAT = "%Y-%m-%d %H:%M"


def label_of(plant: Plant) -> str:
    """The SKU, else the `PLT` number (SOP principle 3)."""
    return plant.sku_id or plant_id(plant.pk)


def plant_url(plant_pk: int, action: str = "") -> str:
    return reverse("plant_edit" if action == "edit" else "plant", args=[plant_pk])


def status_text(plant: Plant) -> str:
    return str(PlantStatus(plant.status).label)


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


def plants_table(hits: list[Hit], empty: Empty) -> Table:
    """Label (main, a link), Genus, Name, Status, and why it matched if it did."""
    with_note = any(hit_note(hit) for hit in hits)
    columns = (
        Column(_("Label"), is_main=True),
        Column(_("Genus")),
        Column(_("Name")),
        Column(_("Status")),
        *((Column(_("Match")),) if with_note else ()),
    )
    rows = tuple(
        Row(
            cells=(
                label_of(hit.plant),
                hit.plant.genus.name,
                hit.plant.full_name,
                status_text(hit.plant),
                *((hit_note(hit),) if with_note else ()),
            ),
            href=plant_url(hit.plant.pk),
        )
        for hit in hits
    )
    return Table(columns=columns, rows=rows, empty=empty)


def nothing_found(typed: str, genus_code: str | None, may_register: bool) -> Empty:
    if not typed.strip():
        message = _("No plants yet.")
    else:
        message = _("No plant matches %(typed)s.") % {"typed": typed}
    if not may_register:
        return Empty(message)
    link = register_link(typed, genus_code) if typed.strip() else reverse("plant_new")
    return Empty(message, _("Register a plant"), link)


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
        Fact(_("Source"), str(source)),
        Fact(_("Seller or source note"), plant.source_note or "—"),
        Fact(_("Notes"), plant.notes or "—"),
        Fact(
            _("Registered by"),
            registered_by.first_name or registered_by.email,
        ),
        Fact(_("Registered"), when),
    ]
    if show_zoho:
        facts.append(Fact(_("Zoho reference"), plant.zoho_ref or "—"))
    return Detail(
        title=f"{plant.genus.name} {plant.full_name}",
        line=f"{label_of(plant)} · {status_text(plant)}",
        facts=tuple(facts),
    )
