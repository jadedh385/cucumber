"""Forms for the list pages (U0.10b design §4, §5).

They read what was typed and hand it on as it is: the writers in
services.py trim and check it, so a page shows the same refusals a script
gets. Each form maps a writer's rule to the field it shows under; a rule
not in the map is a message on top.
"""

from typing import Any, ClassVar

from django import forms
from django.utils.translation import gettext_lazy as _

from cucumber.core.audit import Reason
from cucumber.core.kit import ReasonChoiceField
from cucumber.references.lists import (
    EDITABLE_TABLES,
    LIST_RULES,
    SUBCULTURE_DAYS_MAX,
    ListName,
)
from cucumber.references.models import ReasonList
from cucumber.references.pages import label_title
from cucumber.references.services import label_rule, unique_rule

# Every rule a label can break, in any list (design §5): the writers' names.
LABEL_RULES = {
    rule
    for name in map(ListName, EDITABLE_TABLES)
    for rule in (label_rule(name), unique_rule(name), f"{name.value}_label_chars")
} | {f"{name}_label_off" for name, rules in LIST_RULES.items() if rules.key_made}
CODE_RULES = {
    *(rule for rules in LIST_RULES.values() for rule in rules.code_rules),
    *(f"{table}_pkey" for table in EDITABLE_TABLES),
}
CODE_HINTS = {
    ListName.MEDIA_CODES: _("Capital letters and digits, e.g. M005"),
    ListName.GENERA: _("3 capital letters, e.g. PHL"),
    ListName.CONTAINER_TYPES: _("Small letters, digits and _, e.g. jiffy_pot"),
    ListName.SALE_CHANNELS: _("Small letters, digits and _, e.g. market_stall"),
}


def label_field(name: ListName) -> forms.CharField:
    """A label (a genus: Name), passed on untrimmed; the writer decides."""
    return forms.CharField(label=label_title(name), required=False, strip=False)


class AddItemForm(forms.Form):
    """A new item's code and label (AC28); the label alone on a list that makes
    its keys (U3.4a F7)."""

    REFUSAL_FIELDS: ClassVar[dict[str, str]] = {
        **dict.fromkeys(CODE_RULES, "code"),
        **dict.fromkeys(LABEL_RULES, "label"),
    }

    def __init__(self, name: ListName, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        if not LIST_RULES[name].key_made:
            self.fields["code"] = forms.CharField(
                label=_("Code"), required=False, strip=False, help_text=CODE_HINTS[name]
            )
        self.fields["label"] = label_field(name)


class LabelForm(forms.Form):
    """Change an item's label (AC29)."""

    REFUSAL_FIELDS: ClassVar[dict[str, str]] = dict.fromkeys(LABEL_RULES, "label")

    def __init__(self, name: ListName, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["label"] = label_field(name)


class SubcultureDaysForm(forms.Form):
    """A stage's days between subcultures; blank clears them (U2.2 F9)."""

    REFUSAL_FIELDS: ClassVar[dict[str, str]] = {
        "stages_subculture_days_positive": "days"
    }

    days = forms.IntegerField(
        label=_("Days between subcultures"),
        required=False,
        min_value=1,
        max_value=SUBCULTURE_DAYS_MAX,
        help_text=_("Blank: batches at this stage are never listed as due"),
    )


class SwitchOffForm(forms.Form):
    """An `archive` reason and an optional note (AC30).

    No length limit of its own: the writer's 500 characters decide.
    """

    reason_code = ReasonChoiceField(ReasonList.ARCHIVE, label=_("Reason"))
    note = forms.CharField(label=_("Note"), required=False)

    REFUSAL_FIELDS: ClassVar[dict[str, str]] = {
        "reason_required": "reason_code",
        "reason_wrong_list": "reason_code",
        "reason_note_too_long": "note",
    }

    def reason(self) -> Reason | None:
        """The picked reason with its note, or None when none was picked."""
        code = self.cleaned_data.get("reason_code", "").strip()
        return Reason(code, self.cleaned_data.get("note", "")) if code else None


class SwitchOnForm(forms.Form):
    """Switch on is a button: no field, so every refusal is a page message."""

    REFUSAL_FIELDS: ClassVar[dict[str, str]] = {}
