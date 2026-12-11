"""The review page's forms (U1.8 §5.2).

A filter that isn't valid is dropped, never an error page (F16), and the
queue's address is always rebuilt from the valid filters, never taken from the
client (F20, A-3).
"""

import uuid
from datetime import date, timedelta
from typing import Any
from urllib.parse import urlencode

from django import forms
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.http import QueryDict
from django.urls import reverse
from django.utils.functional import lazy
from django.utils.translation import gettext_lazy as _

from cucumber.accounts.services import worker_choices
from cucumber.batches.models import Batch
from cucumber.core.audit import LONGEST_NOTE
from cucumber.core.dates import bangkok_today, iso_week, week_words
from cucumber.core.refusals import message_for
from cucumber.events.reviews import QueueFilter

FILTER_FIELDS = ("week", "person", "batch")
# A week outside these years would overflow the date sums in `filter_q`.
WEEK_YEARS = range(2000, 2101)
# shortcut: the dropdown goes back two years, raise it if older entries still wait
WEEKS_OFFERED = 104


class WeekField(forms.Field):
    """An ISO week such as `2026-W47`, kept as its Monday (F12)."""

    widget = forms.Select(attrs={"class": "select min-h-11"})

    def to_python(self, value: Any) -> date | None:
        text = str(value or "").strip()
        if not text:
            return None
        try:
            year, week = text.split("-W")
            if int(year) not in WEEK_YEARS:
                raise ValueError(year)
            return date.fromisocalendar(int(year), int(week), 1)
        except ValueError:
            raise ValidationError(_("That isn't a week.")) from None


def week_choices(chosen: date | None) -> list[tuple[str, str]]:
    """This week and those before, newest first; always the chosen one."""
    today = bangkok_today()
    days = [today - timedelta(weeks=n) for n in range(WEEKS_OFFERED)]
    offered = {iso_week(day): week_words(day) for day in days}
    if chosen:
        offered[iso_week(chosen)] = week_words(chosen)
    newest_first = sorted(offered.items(), reverse=True)
    return [("", str(_("Any week"))), *newest_first]


class PersonField(forms.ModelChoiceField):  # type: ignore[type-arg]
    """Who did the work: names only, never ids, usernames or emails (S-6)."""

    def label_from_instance(self, obj: Any) -> str:
        return obj.first_name or str(_("(no name)"))


class QueueFilterForm(forms.Form):
    """The queue's own query string: week, person, batch and page (GET)."""

    week = WeekField(required=False, label=_("Week"))
    batch = forms.ModelChoiceField(
        Batch.objects.all(),
        required=False,
        widget=forms.HiddenInput,
    )
    page = forms.IntegerField(min_value=1, required=False, widget=forms.HiddenInput)

    def __init__(self, data: QueryDict | None = None, **kwargs: Any) -> None:
        super().__init__(data, **kwargs)
        self.fields["person"] = PersonField(
            User.objects.filter(pk__in=[pk for pk, _name in worker_choices()]).order_by(
                "first_name", "pk"
            ),
            required=False,
            label=_("Person"),
            empty_label=_("Anyone"),
        )
        self.is_valid()  # the filters are read-only: validate once, up front
        chosen = self.cleaned_data.get("week")
        self.fields["week"].widget.choices = week_choices(chosen)

    @property
    def has_bad_filter(self) -> bool:
        """A week, person or batch was given that isn't valid (F16)."""
        return any(name in self.errors for name in FILTER_FIELDS)

    @property
    def page_number(self) -> int:
        return self.cleaned_data.get("page") or 1

    @property
    def chosen_batch(self) -> Batch | None:
        return self.cleaned_data.get("batch")

    def filters(self) -> QueueFilter:
        person = self.cleaned_data.get("person")
        return QueueFilter(
            week=self.cleaned_data.get("week"),
            staff_id=person.pk if person else None,
            batch_id=self.chosen_batch.pk if self.chosen_batch else None,
        )

    def query(self, **more: object) -> dict[str, str]:
        """The valid filters (and the page, if given) as query parameters."""
        week = self.cleaned_data.get("week")
        person = self.cleaned_data.get("person")
        found: dict[str, object] = {
            "week": iso_week(week) if week else None,
            "person": person.pk if person else None,
            "batch": self.chosen_batch.pk if self.chosen_batch else None,
            "page": self.cleaned_data.get("page"),
            **more,
        }
        return {name: str(value) for name, value in found.items() if value}


def address(query: dict[str, str]) -> str:
    base = reverse("review_queue")
    return f"{base}?{urlencode(query)}" if query else base


def queue_url(query: QueryDict) -> str:
    """The queue's address from its own valid filters, never the client's (F20)."""
    return address(QueueFilterForm(query).query())


class UuidsField(forms.Field):
    """Posted operation ids: strict UUIDs, each once, in the order posted."""

    widget = forms.MultipleHiddenInput

    def to_python(self, value: Any) -> tuple[uuid.UUID, ...]:
        try:
            return tuple(dict.fromkeys(uuid.UUID(str(each)) for each in value or []))
        except ValueError:
            raise ValidationError(_("That entry isn't valid.")) from None


class MarkForm(forms.Form):
    """What the queue posts: `one` (an item's own button), or `mark=ticked`
    with the ticked `item`s, or `mark=all` with the page's `all_on_page`."""

    one = forms.UUIDField(required=False)
    mark = forms.ChoiceField(
        choices=[("ticked", "ticked"), ("all", "all")], required=False
    )
    item = UuidsField(required=False)
    all_on_page = UuidsField(required=False)

    def operation_ids(self) -> tuple[uuid.UUID, ...]:
        data = self.cleaned_data
        if data["one"]:
            return (data["one"],)
        chosen = {"ticked": "item", "all": "all_on_page"}.get(data["mark"])
        return data[chosen] if chosen else ()


class EventReviewForm(forms.Form):
    """The event page's mark: an optional note."""

    note = forms.CharField(
        label=_("Note"),
        required=False,
        strip=False,
        max_length=LONGEST_NOTE,
        error_messages={"max_length": lazy(message_for, str)("reason_note_too_long")},
        widget=forms.Textarea(attrs={"rows": 2}),
    )
