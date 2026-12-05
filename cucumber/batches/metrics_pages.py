"""What the Metrics views share (U5.1a design §5, U5.1b design §5): the date
form, the dates in the address, and the links to the tables.
"""

from collections.abc import Mapping
from datetime import date
from typing import Any
from urllib.parse import urlencode

from django import forms
from django.contrib.auth.models import User
from django.core.validators import MaxValueValidator, MinValueValidator
from django.http import HttpRequest
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from cucumber.batches.growth import Growth
from cucumber.batches.metrics import By, Period, last_weeks, may_see_staff

PAGE_SIZE = 50
# Outside these the date sums overflow; no batch is dated there.
EARLIEST, LATEST = date(2000, 1, 1), date(2100, 12, 31)
BAD_DATE = gettext_lazy("Enter the date as day, month and year.")
TABLE_NAMES: dict[By | Growth, Any] = {
    By.PLANT: gettext_lazy("Plant"),
    By.MEDIUM: gettext_lazy("Medium"),
    By.WEEK: gettext_lazy("Week"),
    By.STAFF: gettext_lazy("Staff"),
    By.OUTPUT: gettext_lazy("Output"),
    Growth.FACTOR: gettext_lazy("Multiplication"),
    Growth.STAGE: gettext_lazy("Stages"),
    Growth.SALEABLE: gettext_lazy("Weeks to saleable"),
}


def day_field(label: str) -> forms.DateField:
    return forms.DateField(
        label=label,
        required=False,
        widget=forms.DateInput(
            attrs={"type": "date", "class": "input"}, format="%Y-%m-%d"
        ),
        error_messages={"invalid": BAD_DATE},
        validators=[
            MinValueValidator(EARLIEST, BAD_DATE),
            MaxValueValidator(LATEST, BAD_DATE),
        ],
    )


class PeriodForm(forms.Form):
    """`?from=&to=` ("from" is a Python word, so the fields are added here)."""

    def __init__(self, data: Mapping[str, str], first_label: str = "") -> None:
        super().__init__(data)
        self.fields["from"] = day_field(first_label or _("Put on from"))
        self.fields["to"] = day_field(_("to"))

    def clean(self) -> dict[str, Any]:
        found = super().clean() or {}
        first, last = found.get("from"), found.get("to")
        if first and last and first > last:
            raise forms.ValidationError(_("The first date is after the last date."))
        return found

    def period(self) -> Period | None:
        """None when a date is wrong."""
        if not self.is_valid():
            return None
        return Period(self.cleaned_data["from"], self.cleaned_data["to"])


def chosen_dates(request: HttpRequest) -> dict[str, str]:
    """`from` and `to` as asked."""
    return {name: request.GET.get(name, "") for name in ("from", "to")}


def picked_dates(request: HttpRequest) -> dict[str, str]:
    """`from` and `to` if the address has either; else nothing."""
    asked = "from" in request.GET or "to" in request.GET
    return chosen_dates(request) if asked else {}


def twelve_weeks() -> dict[str, str]:
    opened = last_weeks()
    return {"from": str(opened.first), "to": str(opened.last)}


def opening_dates(by: By | Growth) -> dict[str, str]:
    """What a table opens on: all dates for Stages and Weeks to saleable (U5.1b
    F15), else the last 12 weeks."""
    if by in (Growth.STAGE, Growth.SALEABLE):
        return {"from": "", "to": ""}
    return twelve_weeks()


def table_href(by: By | Growth, picked: Mapping[str, str]) -> str:
    return f"{reverse('metrics')}?{urlencode({'by': by.value, **picked})}"


def back_href(by: By | Growth, dates: Mapping[str, str]) -> str:
    """A list's way back. A list's address always has both dates, so the ones
    its table opens on are dropped: the person didn't choose them."""
    return table_href(by, {} if dates == opening_dates(by) else dates)


def table_links(
    user: User, current: By | Growth, picked: Mapping[str, str]
) -> tuple[tuple[str, str, bool], ...]:
    """(name, address, is this one) for each table `user` may see. A link
    carries only dates the person chose, so each table opens on its own."""
    staff = may_see_staff(user)
    return tuple(
        (name, table_href(each, picked), each is current)
        for each, name in TABLE_NAMES.items()
        if each is not By.STAFF or staff
    )
