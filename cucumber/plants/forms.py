"""Forms for the plant pages (U1.1 design §4, §5, §9).

They read what was typed and hand it on as it is: the services trim and check
it, so a page shows the same refusals a script gets. Each form maps a rule to
the field it shows under; a rule not in the map is a message on top.
"""

from copy import deepcopy
from typing import Any, ClassVar

from django import forms
from django.utils.html import escape
from django.utils.translation import gettext_lazy as _

from cucumber.core.kit import ListChoiceField, ReasonChoiceField
from cucumber.plants.lifecycle import REASON_LISTS, Move
from cucumber.plants.models import Plant, PlantSource, PlantStatus
from cucumber.plants.services import PlantField
from cucumber.references.lists import ListName

NAME_RULES = (
    "plant_name_valid",
    "plant_name_too_long",
    "plant_name_chars",
    "plant_name_starts_with_genus",
    "plant_name_is_the_genus",
    "plant_name_unique_in_genus",
)
SOURCE_RULES = ("plant_source_required", "plant_vendor_only_if_purchased")
GENUS_RULES = ("list_item_unknown", "list_item_inactive")
NOTE_RULES = ("plant_note_too_long", "plant_note_chars")
MAX_SKU_CHARS = 12  # three letters and up to nine digits; a tampered field is cut here
CHOOSE_A_SOURCE = ("", _("Choose where it came from"))
SOURCES = [CHOOSE_A_SOURCE, *PlantSource.choices]
# The kit shows help text as HTML (it comes from code), so escape it here.
NAME_HELP = escape(
    _(
        "For example erubescens 'Pink Princess'; sp. when the species is unknown;"
        " sp. 'Red Vein'; a cross 'Pink Princess' x 'White Knight'."
        " Don't type the genus: it is shown in front."
    )
)


def text_field(label: Any, **kwargs: Any) -> forms.CharField:
    """Passed on untrimmed; the service decides."""
    return forms.CharField(label=label, required=False, strip=False, **kwargs)


class RegisterForm(forms.Form):
    """Register a plant (AC5): fields in the design's order."""

    REFUSAL_FIELDS: ClassVar[dict[str, str]] = {
        **dict.fromkeys(GENUS_RULES, "genus"),
        **dict.fromkeys(NAME_RULES, "full_name"),
        **dict.fromkeys(SOURCE_RULES, "source"),
        **dict.fromkeys(NOTE_RULES, "notes"),
    }

    genus = ListChoiceField(ListName.GENERA, label=_("Genus"), required=False)
    full_name = text_field(_("Name"), help_text=NAME_HELP)
    held = forms.ChoiceField(
        label=_("Held now?"),
        choices=[("yes", _("Yes, we have it")), ("no", _("No, we want it"))],
        widget=forms.RadioSelect,
        error_messages={"required": _("Say whether we have it now.")},
    )
    source = forms.ChoiceField(label=_("Source"), choices=SOURCES, required=False)
    source_note = text_field(
        _("Seller or source note"),
        help_text=escape(_("For a purchase, the seller's name")),
    )
    notes = text_field(_("Notes"), widget=forms.Textarea(attrs={"rows": 3}))
    checked = forms.CharField(required=False, widget=forms.HiddenInput)


class CorrectForm(forms.Form):
    """Correct a plant: only the fields open to the person (AC14)."""

    REFUSAL_FIELDS: ClassVar[dict[str, str]] = RegisterForm.REFUSAL_FIELDS

    def __init__(
        self,
        open_fields: frozenset[PlantField],
        plant: Plant,
        *args: Any,
        **kwargs: Any,
    ) -> None:
        kwargs.setdefault(
            "initial",
            {
                "full_name": plant.full_name,
                "source": plant.source or "",
                "source_note": plant.source_note or "",
                "notes": plant.notes,
            },
        )
        super().__init__(*args, **kwargs)
        every: dict[PlantField, forms.Field] = {
            PlantField.NAME: text_field(_("Name"), help_text=NAME_HELP),
            PlantField.SOURCE: forms.ChoiceField(
                label=_("Source"), choices=SOURCES, required=False
            ),
            PlantField.SOURCE_NOTE: text_field(_("Seller or source note")),
            PlantField.NOTES: text_field(
                _("Notes"), widget=forms.Textarea(attrs={"rows": 3})
            ),
        }
        for name, field in every.items():
            if name in open_fields:
                self.fields[name.value] = field


class MoveForm(forms.Form):
    """A confirm page's fields (U1.2 §5.2): only what the move asks for."""

    REFUSAL_FIELDS: ClassVar[dict[str, str]] = {
        "status_note_required": "note",
        "status_note_chars": "note",
        "reason_note_too_long": "note",
        "reason_required": "reason_code",
        "reason_wrong_list": "reason_code",
    }

    from_status = forms.ChoiceField(
        choices=PlantStatus.choices, widget=forms.HiddenInput
    )
    previewed_sku = forms.CharField(
        required=False, max_length=MAX_SKU_CHARS, widget=forms.HiddenInput
    )
    note = text_field(_("Note"), widget=forms.Textarea(attrs={"rows": 3}))

    def __init__(self, move: Move, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        if move is Move.PROMOTE:
            del self.fields["note"]
        else:
            del self.fields["previewed_sku"]
        if move in REASON_LISTS:
            # Copied so the field reads its list's reasons, as a class field is.
            reason = ReasonChoiceField(REASON_LISTS[move], label=_("Reason"))
            self.fields = {"reason_code": deepcopy(reason), **self.fields}
