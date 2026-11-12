"""Forms for the batch pages (U1.3 design §5).

They read what was typed and hand it on: the services check it, so a page
shows the same refusals a script gets. Each form maps a rule to the field it
shows under; a rule not in the map is a message on top.
"""

import uuid
from typing import Any, ClassVar

from django import forms
from django.utils.functional import lazy
from django.utils.html import escape
from django.utils.translation import gettext_lazy as _

from cucumber.core.kit import ListChoiceField, PickedDateField, ReasonChoiceField
from cucumber.core.refusals import message_for
from cucumber.references.fixed import Action, CountUnit
from cucumber.references.lists import ListName
from cucumber.references.models import ReasonList

STEPS = ("check", "save", "change")


said_now = lazy(message_for, str)  # the words are read when the page is drawn


def whole_number(
    label: Any, rule: str, *, required: bool = True, help_text: Any = ""
) -> forms.IntegerField:
    """A whole number; anything else is said in the rule's own words."""
    words = said_now(rule)
    return forms.IntegerField(
        label=label,
        required=required,
        help_text=help_text,
        error_messages={"required": words, "invalid": words},
    )


class OperationForm(forms.Form):
    """Every form carries one `operation_id`, so a double tap saves once (AC6)."""

    operation_id = forms.UUIDField(widget=forms.HiddenInput)

    @classmethod
    def fresh(cls, **initial: Any) -> dict[str, Any]:
        return {"operation_id": uuid.uuid4(), **initial}


class StartForm(OperationForm):
    """Start a batch (§5.3): fields in the design's order."""

    REFUSAL_FIELDS: ClassVar[dict[str, str]] = {
        "batch_lab_needs_stage": "stage",
        "batch_count_unit_valid": "count_unit",
        "batch_seed_lot_unit": "count_unit",
        "start_qty_range": "qty",
        "batch_estimate_vessel_only": "plants_per_vessel",
    }

    location = ListChoiceField(ListName.LOCATIONS, label=_("Location"))
    stage = ListChoiceField(
        ListName.STAGES,
        label=_("Stage"),
        required=False,
        help_text=escape(_("Needed in the Lab")),
    )
    count_unit = forms.ChoiceField(
        label=_("Counts"),
        choices=CountUnit.choices,
        widget=forms.RadioSelect,
        help_text=escape(
            _("Seed lots at S0: mg if weighed, seed if counted one by one")
        ),
        error_messages={"required": _("Choose what this batch counts.")},
    )
    container_type = ListChoiceField(
        ListName.CONTAINER_TYPES, label=_("Container type")
    )
    qty = whole_number(_("How many"), "start_qty_range")
    plants_per_vessel = whole_number(
        _("Plants per vessel"),
        "batch_estimate_vessel_only",
        required=False,
        help_text=escape(_("Only for vessels")),
    )
    date = PickedDateField(label=_("Date"))
    step = forms.ChoiceField(
        choices=[(step, step) for step in STEPS],
        required=False,
        widget=forms.HiddenInput,
    )

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        # A convenience over the server rule (batch_estimate_vessel_only):
        # grey the estimate out unless the unit is vessel. start-form.js keeps
        # it right as the unit changes; a greyed field is not posted.
        unit = self.data.get("count_unit") if self.is_bound else None
        if unit != CountUnit.VESSEL:
            self.fields["plants_per_vessel"].widget.attrs["disabled"] = True


class SplitForm(OperationForm):
    """Split units into a new batch (§5.4)."""

    REFUSAL_FIELDS: ClassVar[dict[str, str]] = {
        "split_qty_positive": "qty",
        "split_more_than_left": "qty",
        "split_needs_note": "note",
        "split_note_chars": "note",
        "reason_note_too_long": "note",
    }

    qty = whole_number(_("How many"), "split_qty_positive")
    note = forms.CharField(
        label=_("Note"),
        required=False,
        strip=False,
        widget=forms.Textarea(attrs={"rows": 3}),
    )
    date = PickedDateField(label=_("Date"))


class CloseForm(OperationForm):
    """Close a batch at 0 (§5.5)."""

    date = PickedDateField(label=_("Date"))


class ReopenForm(OperationForm):
    """Reopen by voiding the Close (§5.6): a reason from the `void` list, a note."""

    REFUSAL_FIELDS: ClassVar[dict[str, str]] = {
        "reason_required": "reason_code",
        "event_reason_required": "reason_code",
        "reason_wrong_list": "reason_code",
        "split_note_chars": "note",
        "reason_note_too_long": "note",
    }

    reason_code = ReasonChoiceField(ReasonList.VOID, label=_("Reason"))
    note = forms.CharField(
        label=_("Note"),
        required=False,
        strip=False,
        widget=forms.Textarea(attrs={"rows": 3}),
    )


# ---------------------------------------------------------- the log pages (U1.4a)


def qty_words(least: int) -> str:
    return message_for("log_qty_range").format(least=least)


lazy_qty_words = lazy(qty_words, str)  # the words are read when the page is drawn


def log_qty(label: Any, least: int) -> forms.IntegerField:
    """A whole number; anything else is said in `log_qty_range`'s words (AC8, S6)."""
    words = lazy_qty_words(least)
    return forms.IntegerField(
        label=label, error_messages={"required": words, "invalid": words}
    )


class LogForm(OperationForm):
    """What every log page asks, in the design's order (§5.2): its own fields
    first, then the date, the note and the hidden step."""

    REFUSAL_FIELDS: ClassVar[dict[str, str]] = {
        "log_qty_range": "qty",
        "log_more_than_left": "qty",
        "split_note_chars": "note",
        "reason_note_too_long": "note",
        "event_within_7_days": "date",
        "event_not_in_future": "date",
    }
    field_order: ClassVar[list[str]] = [  # type: ignore[misc]
        "operation_id", "qty", "reason_code", "sale_channel", "order_id",
        "date", "note", "step",
    ]  # fmt: skip

    date = PickedDateField(label=_("Date"))
    note = forms.CharField(
        label=_("Note"),
        required=False,
        strip=False,
        widget=forms.Textarea(attrs={"rows": 3}),
    )
    step = forms.ChoiceField(
        choices=[(step, step) for step in STEPS],
        required=False,
        widget=forms.HiddenInput,
    )


class CountForm(LogForm):
    qty = log_qty(_("Counted now"), 0)


class ReasonedForm(LogForm):
    """Contamination, Out and Loss: units out, and why."""

    REFUSAL_FIELDS: ClassVar[dict[str, str]] = {
        **LogForm.REFUSAL_FIELDS,
        "reason_required": "reason_code",
        "reason_wrong_list": "reason_code",
        "event_reason_required": "reason_code",
    }
    qty = log_qty(_("How many"), 1)


class ContaminationForm(ReasonedForm):
    reason_code = ReasonChoiceField(ReasonList.CONTAMINATION, label=_("Reason"))


class OutForm(ReasonedForm):
    reason_code = ReasonChoiceField(ReasonList.OUT, label=_("Reason"))


class LossForm(ReasonedForm):
    reason_code = ReasonChoiceField(ReasonList.LOSS, label=_("Reason"))


class SaleForm(LogForm):
    """A sale: units out, its channel and its order ID (D-28: no price)."""

    REFUSAL_FIELDS: ClassVar[dict[str, str]] = {
        **LogForm.REFUSAL_FIELDS,
        "sale_channel_required": "sale_channel",
        "list_item_unknown": "sale_channel",
        "list_item_inactive": "sale_channel",
        "event_sale_channel": "sale_channel",
        "sale_order_id_valid": "order_id",
        "event_order_id_valid": "order_id",
        "event_sale_order_id": "order_id",
    }
    qty = log_qty(_("How many"), 1)
    sale_channel = ListChoiceField(
        ListName.SALE_CHANNELS,
        label=_("Channel"),
        error_messages={"required": said_now("sale_channel_required")},
    )
    order_id = forms.CharField(label=_("Order ID"), required=False, strip=False)


LOG_FORMS: dict[str, type[LogForm]] = {
    Action.COUNT: CountForm,
    Action.CONTAMINATION: ContaminationForm,
    Action.OUT: OutForm,
    Action.SALE: SaleForm,
    Action.LOSS: LossForm,
}
