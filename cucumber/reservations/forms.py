"""The Reserve and Release forms (U5.7 design §4, §6)."""

from typing import ClassVar

from django import forms
from django.utils.translation import gettext_lazy as _

from cucumber.batches.forms import STEPS, OperationForm, said_now, whole_number
from cucumber.core.kit import ListChoiceField
from cucumber.references.lists import ListName
from cucumber.reservations.models import ReleaseReason

QTY_RULE = "reservation_qty_range"
REASONS = [
    ("", _("Choose a reason")),
    (ReleaseReason.CANCELLED.value, _("Order cancelled")),
    (ReleaseReason.REDUCED.value, _("Order reduced")),
]


def step_field() -> forms.ChoiceField:
    return forms.ChoiceField(
        choices=[(step, step) for step in STEPS],
        required=False,
        widget=forms.HiddenInput,
    )


class ReserveForm(OperationForm):
    REFUSAL_FIELDS: ClassVar[dict[str, str]] = {
        QTY_RULE: "qty",
        "sale_channel_required": "sale_channel",
        "list_item_unknown": "sale_channel",
        "list_item_inactive": "sale_channel",
        "sale_order_id_valid": "order_id",
        "reservation_exists": "order_id",
    }

    sale_channel = ListChoiceField(
        ListName.SALE_CHANNELS,
        label=_("Channel"),
        error_messages={"required": said_now("sale_channel_required")},
    )
    order_id = forms.CharField(label=_("Order ID"), required=False, strip=False)
    qty = whole_number(_("How many"), QTY_RULE)
    step = step_field()


class ReleaseForm(OperationForm):
    REFUSAL_FIELDS: ClassVar[dict[str, str]] = {
        QTY_RULE: "qty",
        "release_more_than_open": "qty",
        "release_reason_required": "reason",
    }

    qty = whole_number(_("How many"), QTY_RULE)
    reason = forms.ChoiceField(
        label=_("Reason"),
        choices=REASONS,
        error_messages={
            "required": said_now("release_reason_required"),
            "invalid_choice": said_now("release_reason_required"),
        },
    )
    step = step_field()
