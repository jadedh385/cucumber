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
from django.http import Http404, HttpRequest
from django.urls import reverse
from django.utils.datastructures import MultiValueDict
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from cucumber.batches.growth import Growth
from cucumber.batches.media_results import rate_words
from cucumber.batches.metrics import By, Cell, Period, last_weeks, may_see_staff
from cucumber.ids.formats import plant_label
from cucumber.plants.models import Plant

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


def plant_choices() -> dict[str, str]:
    """The plants with a batch, `PHL004 · Full name` by key (U5.3 F15)."""
    found = (
        Plant.objects.filter(batches__isnull=False)
        .values_list("pk", "sku_id", "full_name")
        .distinct()
    )
    labelled = (
        (str(pk), f"{plant_label(sku, pk)} · {name}") for pk, sku, name in found
    )
    return dict(sorted(labelled, key=lambda pair: pair[1]))


class DashboardForm(PeriodForm):
    """The dates, one plant, and "Just me" for a role with its own figures."""

    def __init__(
        self, data: Mapping[str, Any], plants: Mapping[str, str], may_ask_me: bool
    ) -> None:
        super().__init__(data)
        self.fields["plant"] = forms.ChoiceField(
            label=_("Plant"),
            required=False,
            choices=[("", _("All plants")), *plants.items()],
            widget=forms.Select(attrs={"class": "select"}),
            error_messages={"invalid_choice": _("Choose a plant from the list.")},
        )
        if may_ask_me:
            self.fields["me"] = forms.BooleanField(
                label=_("Just me"),
                required=False,
                widget=forms.CheckboxInput(attrs={"class": "checkbox"}),
            )


def asks_for_me(request: HttpRequest) -> bool:
    """Is "Just me" on, read as the checkbox reads it."""
    return bool(
        forms.CheckboxInput().value_from_datadict(request.GET, MultiValueDict(), "me")
    )


def asked_plant(request: HttpRequest) -> tuple[int, str] | None:
    """A list's `plant` and its label; None for all; anything else is a 404."""
    asked = request.GET.get("plant", "")
    if not asked:
        return None
    if not (asked.isascii() and asked.isdigit()):
        raise Http404
    found = Plant.objects.filter(pk=int(asked)).values_list("sku_id", "full_name")
    if not found:
        raise Http404
    sku, name = found[0]
    return int(asked), f"{plant_label(sku, int(asked))} · {name}"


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


def list_back_href(
    request: HttpRequest, by: By | Growth, dates: Mapping[str, str]
) -> str:
    """To the Dashboard with its filters when the list was opened from it, else
    to the line's table."""
    if request.GET.get("back") != "dashboard":
        return back_href(by, dates)
    query = {"plant": request.GET.get("plant", "")}
    if not (by is Growth.STAGE and not any(dates.values())):  # chart 6's own
        query |= dates
    if asks_for_me(request) or request.GET.get("back_me") == "1":
        query["me"] = "1"
    return f"{reverse('metrics')}?{urlencode(query)}"


def kept_filters(request: HttpRequest) -> dict[str, str]:
    """What a list's page links carry on besides its line."""
    return {
        name: request.GET[name]
        for name in ("plant", "me", "back", "back_me")
        if name in request.GET
    }


def table_links(
    user: User, current: By | Growth | None, picked: Mapping[str, str]
) -> tuple[tuple[str, str, bool], ...]:
    """(name, address, is this one) for the Dashboard (None), then each table
    `user` may see. A link carries only dates the person chose, so each opens
    on its own."""
    staff = may_see_staff(user)
    query = f"?{urlencode(picked)}" if picked else ""
    dashboard = (_("Dashboard"), f"{reverse('metrics')}{query}", current is None)
    return (
        dashboard,
        *(
            (name, table_href(each, picked), each is current)
            for each, name in TABLE_NAMES.items()
            if each is not By.STAFF or staff
        ),
    )


def cell_words(by: By, cell: Cell) -> str:
    """A line's figure, as the tables and the Dashboard show it; an estimate
    reads "about" (U5.8a F5)."""
    if by is By.OUTPUT:
        if cell.is_estimate:
            return _("about %(made)d made") % {"made": cell.made}
        return _("%(made)d made") % {"made": cell.made}
    return rate_words(
        cell.percent, cell.contaminated, cell.put_on, cell.batches, cell.is_estimate
    )
