"""The Change container form (U1.11 §5). It reads what was typed; `container.py`
holds the rules, and a refusal shows under the field it names."""

from typing import Any, ClassVar, Self

from django import forms
from django.http import QueryDict
from django.utils.translation import gettext_lazy as _

from cucumber.batches.forms import STEPS, said_now
from cucumber.batches.models import Batch
from cucumber.batches.services import PLANTS_PER_VESSEL_MAX
from cucumber.core.kit import ListChoiceField
from cucumber.references.fixed import CountUnit
from cucumber.references.lists import ListName


class ContainerForm(forms.Form):
    REFUSAL_FIELDS: ClassVar[dict[str, str]] = {
        "status_note_required": "note",
        "status_note_chars": "note",
        "reason_note_too_long": "note",
        "batch_container_unchanged": "container_type",
        "list_item_unknown": "container_type",
        "list_item_inactive": "container_type",
        "batch_estimate_vessel_only": "plants_per_vessel",
    }
    field_order: ClassVar[list[str]] = [  # type: ignore[misc]
        "container_type", "plants_per_vessel", "note", "seen_container_code", "step",
    ]  # fmt: skip

    container_type = ListChoiceField(ListName.CONTAINER_TYPES, label=_("New container"))
    plants_per_vessel = forms.IntegerField(
        label=_("Plants per vessel"),
        required=False,
        min_value=1,
        max_value=PLANTS_PER_VESSEL_MAX,
        help_text=_("Leave blank to keep it."),
        error_messages={
            key: said_now("batch_estimate_vessel_only")
            for key in ("invalid", "min_value", "max_value")
        },
    )
    note = forms.CharField(
        label=_("Why"),
        required=False,  # the service says "Say why."
        strip=False,
        widget=forms.Textarea(attrs={"rows": 3}),
        help_text=_(
            "Everyone who opens this batch can read this. "
            "Don't put personal details here."
        ),
    )
    seen_container_code = forms.CharField(widget=forms.HiddenInput)
    step = forms.ChoiceField(
        choices=[(step, step) for step in STEPS],
        required=False,
        widget=forms.HiddenInput,
    )

    def __init__(self, batch: Batch, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        # Shown without the current one; a posted current one is still read, so
        # the service can say "already in it" (a resent save, F9).
        field = self.fields["container_type"]
        field.choices = [  # type: ignore[attr-defined]
            choice
            for choice in field.choices  # type: ignore[attr-defined]
            if choice[0] != batch.container_type_id
        ]
        if batch.count_unit != CountUnit.VESSEL:
            del self.fields["plants_per_vessel"]
        elif batch.plants_per_vessel:
            self.fields["plants_per_vessel"].label = _(
                "Plants per vessel (now about %(n)d)"
            ) % {"n": batch.plants_per_vessel}

    def label_of(self, code: str) -> str:
        """The label of a container offered on this form."""
        choices = self.fields["container_type"].choices  # type: ignore[attr-defined]
        return str(dict(choices)[code])

    @classmethod
    def reread(cls, batch: Batch, posted: QueryDict) -> Self:
        """The posted form, now seeing the container the batch has now."""
        now = Batch.objects.get(pk=batch.pk)
        form = cls(now, {**posted.dict(), "seen_container_code": now.container_type_id})
        form.is_valid()
        return form

    @classmethod
    def fresh(cls, batch: Batch) -> dict[str, Any]:
        return {"seen_container_code": batch.container_type_id, "step": "check"}
