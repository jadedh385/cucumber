"""Forms for the batch pages (U1.3 design §5).

They read what was typed and hand it on: the services check it, so a page
shows the same refusals a script gets. Each form maps a rule to the field it
shows under; a rule not in the map is a message on top.
"""

import json
import re
import uuid
from collections.abc import Sequence
from typing import Any, ClassVar

from django import forms
from django.utils.functional import lazy
from django.utils.html import escape
from django.utils.translation import gettext_lazy as _

from cucumber.accounts.services import worker_choices
from cucumber.batches.count_pages import row_facts
from cucumber.batches.models import Batch
from cucumber.batches.pages import name_with_plant
from cucumber.batches.services import START_QTY_MAX
from cucumber.core.kit import (
    CorrectionDateField,
    ListChoiceField,
    PickedDateField,
    ReasonChoiceField,
)
from cucumber.core.refusals import message_for
from cucumber.events.counts import MAX_SHEET_ROWS, SheetRow
from cucumber.events.subculture import CHILD_UNITS, MOST_CHILDREN
from cucumber.references.fixed import SEED_STAGE, Action, CountUnit, count_words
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


STAFF_RULES = {"staff_must_be_you": "staff_id", "staff_not_active": "staff_id"}


class DoneByField(forms.TypedChoiceField):
    """Who did the work: "Me" or an active worker; cleans to an id or None (AC16)."""

    def __init__(self) -> None:
        words = said_now("staff_not_active")
        super().__init__(
            label=_("Done by"),
            required=False,
            choices=[("", _("Me")), *worker_choices()],
            coerce=int,
            empty_value=None,
            error_messages={"invalid_choice": words},
        )


class OperationForm(forms.Form):
    """Every form carries one `operation_id`, so a double tap saves once (AC6).

    `can_enter_for_others` (a reviewer) adds "Done by". A Tech's form has no
    such field, so a posted `staff_id` is dropped (AC16).
    """

    operation_id = forms.UUIDField(widget=forms.HiddenInput)

    def __init__(self, *args: Any, can_enter_for_others: bool = False, **kwargs: Any):
        super().__init__(*args, **kwargs)
        if can_enter_for_others:
            self.fields["staff_id"] = DoneByField()
            if self.field_order:
                self.order_fields(self.field_order)

    @property
    def done_by(self) -> int | None:
        """Who the work is for; None when it is the person saving it."""
        return self.cleaned_data.get("staff_id")

    def done_by_name(self) -> str:
        """The chosen person's name, from the field's own choices; "" for Me."""
        names = dict(self.fields["staff_id"].choices) if self.done_by else {}  # type: ignore[attr-defined]
        return str(names.get(self.done_by, ""))

    @classmethod
    def fresh(cls, **initial: Any) -> dict[str, Any]:
        return {"operation_id": uuid.uuid4(), **initial}


class StartForm(OperationForm):
    """Start a batch (§5.3): fields in the design's order."""

    REFUSAL_FIELDS: ClassVar[dict[str, str]] = {
        "batch_lab_needs_stage": "stage",
        "batch_count_unit_valid": "count_unit",
        "batch_seed_lot_unit": "count_unit",
        "batch_count_unit_retired": "count_unit",
        "start_qty_range": "qty",
        "batch_estimate_vessel_only": "plants_per_vessel",
        "batch_needs_medium": "media_code",
        "batch_blank_stage_collection_only": "stage",
        **STAFF_RULES,
    }

    location = ListChoiceField(ListName.LOCATIONS, label=_("Location"))
    stage = ListChoiceField(
        ListName.STAGES,
        label=_("Stage"),
        required=False,
        help_text=escape(_("Needed in the Lab")),
    )
    media_code = ListChoiceField(
        ListName.MEDIA_CODES,
        label=_("Medium"),
        required=False,
        help_text=escape(_("Needed in the Lab before P4")),
    )
    count_unit = forms.ChoiceField(
        label=_("Counts"),
        # `mg` is for old rows only (U5.10)
        choices=[c for c in CountUnit.choices if c[0] != CountUnit.MG],
        widget=forms.RadioSelect,
        help_text=escape(
            _(
                "Seed lots at S0: seed if counted one by one, "
                "vessel if too small to count"
            )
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
        **STAFF_RULES,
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

    REFUSAL_FIELDS: ClassVar[dict[str, str]] = {**STAFF_RULES}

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
        **STAFF_RULES,
    }
    field_order: ClassVar[list[str]] = [  # type: ignore[misc]
        "operation_id", "qty", "reason_code", "sale_channel", "order_id",
        "date", "staff_id", "note", "step",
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
        "sale_already_recorded": "order_id",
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


# ------------------------------------------------------ Void and Correct (U1.4b)

REASON_RULES = {
    "reason_required": "reason_code",
    "event_reason_required": "reason_code",
    "reason_wrong_list": "reason_code",
    "split_note_chars": "note",
    "reason_note_too_long": "note",
}


class FixForm(OperationForm):
    """What both fix pages ask: a reason, a note and the hidden step."""

    REFUSAL_FIELDS: ClassVar[dict[str, str]] = {**REASON_RULES}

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


class VoidForm(FixForm):
    """Void an entry (§5.3): a reason from the `void` list."""

    field_order: ClassVar[list[str]] = ["operation_id", "reason_code", "note", "step"]  # type: ignore[misc]

    reason_code = ReasonChoiceField(ReasonList.VOID, label=_("Reason"))


class CorrectForm(FixForm):
    """Correct an entry (§5.4): one quantity named for the entry, the date, and
    the stage on a Start's own Intake. A field left as it is means "keep".

    No reason is asked: the service's `Restated.reason_code` names it from
    what changed."""

    REFUSAL_FIELDS: ClassVar[dict[str, str]] = {
        "split_note_chars": "note",
        "reason_note_too_long": "note",
        "event_within_7_days": "date",
        "event_not_in_future": "date",
        "batch_count_not_negative": "qty",
        "subculture_nothing_to_cut": "date",
        "event_correction_keeps_shape": "qty",
        "correction_no_change": "qty",
        "event_qty_not_negative": "qty",
        "event_counted_not_negative": "qty",
        "list_item_unknown": "stage",
        "list_item_inactive": "stage",
    }
    field_order: ClassVar[list[str]] = [  # type: ignore[misc]
        "operation_id", "qty", "date", "stage", "note", "step",
    ]  # fmt: skip

    date = CorrectionDateField(label=_("Date"), required=False)  # none: keep
    stage = ListChoiceField(ListName.STAGES, label=_("Stage"), required=False)

    def __init__(
        self,
        *args: Any,
        qty_label: Any,
        least: int,
        has_stage: bool,
        has_qty: bool = True,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        if has_qty:
            self.fields["qty"] = log_qty(qty_label, least)
        if not has_stage:
            del self.fields["stage"]
        self.order_fields(self.field_order)


# ------------------------------------------- Subculture, Quarantine, Release (U1.5)


def session_qty(label: Any, least: int, *, required: bool = True) -> forms.IntegerField:
    """Like `log_qty`, but the form holds the range itself, so a refusal shows
    under the right one of the session's several numbers (the service still
    checks them all)."""
    words = lazy_qty_words(least)
    return forms.IntegerField(
        label=label,
        required=required,
        min_value=least,
        max_value=START_QTY_MAX,
        error_messages={
            rule: words for rule in ("required", "invalid", "min_value", "max_value")
        },
    )


class UnchosenSelect(forms.Select):
    """A select whose "Choose…" is not marked selected: nothing is pre-picked."""

    def format_value(self, value: Any) -> list[str]:
        return [each for each in super().format_value(value) if each]


class QuarantineForm(LogForm):
    """Move units into a quarantined batch (§5.4)."""

    qty = log_qty(_("How many"), 1)


class ReleaseForm(LogForm):
    """Clear a batch's quarantine (§5.4): a note, the date, Done by."""


class SubcultureForm(LogForm):
    """The subculture session (§5.2), fields in the design's order."""

    REFUSAL_FIELDS: ClassVar[dict[str, str]] = {
        **LogForm.REFUSAL_FIELDS,
        "log_qty_range": "taken",
        "log_more_than_left": "taken",
        "subculture_none_used": "taken",
        "subculture_none_taken": "taken",
        "subculture_nothing_to_cut": "taken",
        "subculture_children_range": "children",
        "subculture_child_unit": "count_unit",
        "subculture_needs_medium": "media_code",
        "batch_estimate_vessel_only": "plants_per_vessel",
        "batch_lab_needs_stage": "stage",
        "subculture_child_not_seed": "stage",
        "note_reserved_start": "note",
        "reason_required": "thrown_reason",
        "reason_wrong_list": "thrown_reason",
        "event_reason_required": "thrown_reason",
    }
    field_order: ClassVar[list[str]] = [  # type: ignore[misc]
        "operation_id", "taken", "children", "per_child", "count_unit",
        "container_type", "plants_per_vessel", "media_code", "stage", "thrown",
        "thrown_reason", "kept", "note", "date", "staff_id", "step",
    ]  # fmt: skip

    taken = session_qty(_("Units taken"), 0)
    children = forms.IntegerField(
        label=_("New batches"),
        min_value=1,
        max_value=MOST_CHILDREN,
        error_messages={
            rule: said_now("subculture_children_range")
            for rule in ("required", "invalid", "min_value", "max_value")
        },
    )
    per_child = session_qty(_("In each new batch"), 1)
    count_unit = forms.ChoiceField(
        label=_("Counts"),
        choices=[choice for choice in CountUnit.choices if choice[0] in CHILD_UNITS],
        widget=forms.RadioSelect,
        initial=CountUnit.PLANT,
        error_messages={"required": said_now("subculture_child_unit")},
    )
    container_type = ListChoiceField(
        ListName.CONTAINER_TYPES, label=_("Container type")
    )
    plants_per_vessel = whole_number(
        _("Plants per vessel"),
        "batch_estimate_vessel_only",
        required=False,
        help_text=escape(_("Only for vessels. A guess is fine.")),
    )
    media_code = ListChoiceField(
        ListName.MEDIA_CODES,
        label=_("Medium"),
        error_messages={"required": said_now("subculture_needs_medium")},
    )
    stage = ListChoiceField(
        ListName.STAGES,
        label=_("Stage"),
        widget=UnchosenSelect,
        error_messages={"required": said_now("batch_lab_needs_stage")},
    )
    thrown = session_qty(_("Contaminated, thrown away"), 0, required=False)
    thrown_reason = ReasonChoiceField(ReasonList.CONTAMINATION, label=_("Reason"))
    kept = session_qty(_("Contaminated, kept"), 0, required=False)

    def __init__(self, *args: Any, unit: str, **kwargs: Any) -> None:
        """`unit`: the parent's unit, named in the label (AC19)."""
        super().__init__(*args, **kwargs)
        noun = count_words(unit, 2).partition(" ")[2]  # "vessels", "mg"
        self.fields["taken"].label = _("Units taken (%(unit)s)") % {"unit": noun}
        self.fields["taken"].help_text = escape(
            _("0 if the plants stay in this batch, for example when you cut tops.")
        )
        stage = self.fields["stage"]
        # A new batch never starts at the seed stage (Q2); the service refuses it too.
        stage.choices = [c for c in stage.choices if c[0] != SEED_STAGE]  # type: ignore[attr-defined]

    def clean(self) -> dict[str, Any]:
        data = super().clean() or {}
        if data.get("count_unit") != CountUnit.VESSEL:
            # Hidden when the children count plants: its prefill never blocks (F6).
            self.errors.pop("plants_per_vessel", None)
            data["plants_per_vessel"] = None
        if data.get("taken") == 0:  # cuttings: said under the field filled (U5.11 F2)
            for name in ("thrown", "kept"):
                if data.get(name):
                    self.add_error(name, said_now("subculture_none_taken"))
        return data


# ------------------------------------------------- Change stage, Transfer (U1.6)


class StageChangeForm(LogForm):
    """The whole batch to another stage (§5.2): no blank, no S0, not the current."""

    REFUSAL_FIELDS: ClassVar[dict[str, str]] = {
        **LogForm.REFUSAL_FIELDS,
        "stage_change_needs_stage": "stage",
        "stage_change_same": "stage",
        "stage_change_not_seed": "stage",
        "list_item_inactive": "stage",
        "list_item_unknown": "stage",
    }
    field_order: ClassVar[list[str]] = [  # type: ignore[misc]
        "operation_id", "stage", "date", "staff_id", "note", "step",
    ]  # fmt: skip

    stage = ListChoiceField(
        ListName.STAGES,
        label=_("Stage"),
        error_messages={"required": said_now("stage_change_needs_stage")},
    )

    def __init__(self, *args: Any, current: str | None, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        stage = self.fields["stage"]
        unoffered = {"", SEED_STAGE, current}
        stage.choices = [c for c in stage.choices if c[0] not in unoffered]  # type: ignore[attr-defined]


NEW, EXISTING = "new", "existing"


class TransferForm(LogForm):
    """Units to the other place (§5.2). From a plant batch or a vessel batch
    outside S0 the units may cross: Counts, Container type, the in-number and
    Plants per vessel are asked too (U5.8b F2, F3)."""

    REFUSAL_FIELDS: ClassVar[dict[str, str]] = {
        **LogForm.REFUSAL_FIELDS,
        "transfer_needs_stage": "stage",
        "batch_needs_medium": "media_code",
        **{
            rule: "destination"
            for rule in (
                "destination_not_listed",
                "transfer_same_batch",
                "transfer_destination_quarantined",
                "transfer_other_plant",
                "transfer_other_unit",
                "transfer_same_place",
                "transfer_before_destination",
            )
        },
        "transfer_unit_fields_unused": "qty_in",
        "batch_estimate_vessel_only": "plants_per_vessel",
    }
    field_order: ClassVar[list[str]] = [  # type: ignore[misc]
        "operation_id", "qty", "into", "destination", "count_unit",
        "container_type", "qty_in", "plants_per_vessel", "stage", "media_code",
        "note", "date", "staff_id", "step",
    ]  # fmt: skip

    qty = log_qty(_("How many"), 1)
    into = forms.ChoiceField(
        label=_("Into"),
        widget=forms.RadioSelect,
        error_messages={"invalid_choice": said_now("destination_not_listed")},
    )
    # Only the batches listed: any other id gets one message (review Sec-M1).
    destination = forms.TypedChoiceField(
        label=_("Existing batch"),
        required=False,
        coerce=int,
        empty_value=None,
        error_messages={"invalid_choice": said_now("destination_not_listed")},
    )
    stage = ListChoiceField(
        ListName.STAGES, label=_("Stage"), required=False, widget=UnchosenSelect
    )
    media_code = ListChoiceField(
        ListName.MEDIA_CODES, label=_("Medium"), required=False
    )
    count_unit = forms.ChoiceField(
        label=_("Counts"),
        choices=[c for c in CountUnit.choices if c[0] in CHILD_UNITS],
        required=False,
        widget=forms.RadioSelect,
    )
    container_type = ListChoiceField(
        ListName.CONTAINER_TYPES, label=_("Container type"), required=False
    )
    qty_in = session_qty("", 1, required=False)
    plants_per_vessel = whole_number(
        _("Plants per vessel"),
        "batch_estimate_vessel_only",
        required=False,
        help_text=escape(_("Only for vessels. A guess is fine.")),
    )
    UNIT_FIELDS: ClassVar[tuple[str, ...]] = (
        "count_unit", "container_type", "qty_in", "plants_per_vessel",
    )  # fmt: skip

    def __init__(
        self,
        *args: Any,
        unit: str,
        place: str,
        destinations: list[tuple[int, str]],
        destination_units: dict[int, str] | None = None,
        may_change_unit: bool = False,
        per_vessel: int | None = None,
        **kwargs: Any,
    ) -> None:
        """`place`: where a new batch goes; `destinations`: (id, words) to offer;
        `destination_units`: each one's count unit; `may_change_unit`: the source
        may send its units into the other of plants / vessels (U5.8b F1)."""
        super().__init__(*args, **kwargs)
        self.source_unit = unit
        self.per_vessel = per_vessel  # read by the page: transfer-form.js's factor
        self.destination_units = destination_units or {}
        if may_change_unit:
            self.fields["count_unit"].initial = unit
            in_word = _("Plants in") if unit == CountUnit.VESSEL else _("Vessels in")
            self.fields["qty_in"].label = in_word
            if unit == CountUnit.VESSEL:
                self.fields["qty_in"].help_text = escape(
                    _("Filled from plants per vessel. Type the number you counted.")
                )
        else:
            for name in self.UNIT_FIELDS:
                del self.fields[name]
        noun = count_words(unit, 2).partition(" ")[2]  # "vessels", "mg"
        self.fields["qty"].label = _("How many (%(unit)s)") % {"unit": noun}
        into: list[tuple[str, Any]] = [
            (NEW, _("a new batch at the %(place)s") % {"place": place})
        ]
        if destinations:
            into.append((EXISTING, _("an existing batch")))
        self.fields["into"].choices = into  # type: ignore[attr-defined]
        self.fields["destination"].choices = [("", _("Choose…")), *destinations]  # type: ignore[attr-defined]
        stage = self.fields["stage"]
        stage.choices = [c for c in stage.choices if c[0] != SEED_STAGE]  # type: ignore[attr-defined]

    def clean(self) -> dict[str, Any]:
        data = super().clean() or {}
        if data.get("into") == EXISTING:
            # Stage and medium are hidden for an existing batch and never
            # written to it: a stale value must not block the save (G4 M3).
            for hidden in ("stage", "media_code"):
                self.errors.pop(hidden, None)
                data[hidden] = ""
            if not data.get("destination"):
                self.add_error("destination", message_for("destination_not_listed"))
        self.drop_unit_fields_that_dont_apply(data)
        return data

    def drop_unit_fields_that_dont_apply(self, data: dict[str, Any]) -> None:
        """A move that keeps its unit takes none of the unit fields, an existing
        batch only the in-number, and plants no number: a stale hidden value
        never blocks a save (U1.6 G4 M3, U5.8b F3)."""
        if "count_unit" not in self.fields:
            return
        every = set(self.UNIT_FIELDS)
        if data.get("into") == EXISTING:
            unit = self.destination_units.get(data.get("destination") or 0)
            keeps_unit = unit is None or unit == self.source_unit
            dropped = every - {"qty_in"} if not keeps_unit else every
        else:
            unit = data.get("count_unit") or self.source_unit
            keeps_unit = unit == self.source_unit
            no_number = {"plants_per_vessel"} if unit != CountUnit.VESSEL else set()
            dropped = every if keeps_unit else no_number
        for name in dropped:
            self.errors.pop(name, None)
            data[name] = None
        if (
            not keeps_unit
            and data.get("qty_in") is None
            and "qty_in" not in self.errors
        ):
            self.add_error("qty_in", message_for("log_qty_range").format(least=1))

    @property
    def destination_units_json(self) -> str:
        """Each listed batch's count unit, for transfer-form.js."""
        return json.dumps(self.destination_units)

    qty_max = START_QTY_MAX

    @property
    def has_unit_fields(self) -> bool:
        """The source may send its units across (the page loads transfer-form.js)."""
        return "count_unit" in self.fields

    @property
    def destination_id(self) -> int | None:
        """The existing batch picked; None for a new batch."""
        data = self.cleaned_data
        return data["destination"] if data["into"] == EXISTING else None


# ------------------------------------------------------- Collection count (U1.7)
COUNT_PREFIX = "count-"
# One plain batch id: no sign, no leading 0, ASCII digits only (F5, sec M1).
COUNT_KEY = re.compile(r"count-([1-9][0-9]{0,9})", re.ASCII)


class CountSheetForm(OperationForm):
    """The count sheet (U1.7 §5.2): one optional number per row, one date.

    The rows are the listed ones plus every posted `count-<id>` (F5), so a
    number typed for a batch that left the list is never dropped silently.
    """

    date = PickedDateField(label=_("Date"))
    step = forms.ChoiceField(
        choices=[(step, step) for step in STEPS],
        required=False,
        widget=forms.HiddenInput,
    )

    def __init__(self, *args: Any, rows: Sequence[SheetRow], **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        posted = [key for key in self.data if key.startswith(COUNT_PREFIX)]
        self.has_bad_key = any(not COUNT_KEY.fullmatch(key) for key in posted)
        typed = [key for key in posted if str(self.data.get(key, "")).strip()]
        # Browsers post blank rows too: only typed ones count (Django's field limit
        # bounds the keys posted).
        self.is_too_long = len(typed) > MAX_SHEET_ROWS
        names = {row.batch.pk: name_with_plant(row.batch) for row in rows}
        facts = {row.batch.pk: escape(row_facts(row)) for row in rows}
        if not self.is_too_long:  # never build more than the sheet may hold
            names |= posted_names(posted, set(names))
        for pk, name in names.items():
            self.fields[f"count-{pk}"] = count_field(name, facts.get(pk, ""))
        self.count_names = [f"count-{pk}" for pk in names]

    def clean(self) -> dict[str, Any]:
        data = super().clean() or {}
        if self.has_bad_key:
            raise forms.ValidationError(message_for("count_sheet_bad_row"))
        if self.is_too_long:
            raise forms.ValidationError(message_for("count_sheet_too_long"))
        return data

    def counts(self) -> dict[int, int]:
        """The typed numbers by batch id; blank rows left out (AC5)."""
        data = self.cleaned_data
        return {
            int(name.removeprefix(COUNT_PREFIX)): data[name]
            for name in self.count_names
            if data.get(name) is not None
        }


def posted_names(posted: Sequence[str], listed: set[int]) -> dict[int, str]:
    """The batches posted but not listed, by name; an unknown id by its number."""
    ids = {int(found[1]) for key in posted if (found := COUNT_KEY.fullmatch(key))}
    extra = ids - listed
    known = Batch.objects.filter(pk__in=extra).select_related("plant")
    return {pk: str(pk) for pk in sorted(extra)} | {
        b.pk: name_with_plant(b) for b in known
    }


def count_field(name: str, facts: str) -> forms.IntegerField:
    """A row's number; a bad one is said under it, naming the batch (AC8)."""
    words = message_for("count_row").format(
        batch=name, words=_("Type a whole number of 0 or more.")
    )
    return forms.IntegerField(
        label=name,
        required=False,
        min_value=0,
        help_text=facts,
        error_messages={"invalid": words, "min_value": words},
        widget=forms.NumberInput(attrs={"inputmode": "numeric", "min": 0}),
    )
