"""Reading the lists: the one place later screens and rules ask (U0.9 design §3.2).

No permission check on reading: everyone signed in reads the lists (spec Q2),
and the page checks sign-in (U0.6). Not cached: the lists are a few rows each.
The fixed lists come from `fixed.py` and run no query.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from django.db import models
from django.db.models import F

from cucumber.core.refusals import refuse
from cucumber.references.fixed import (
    MEDIUM_UNTIL_STAGE,
    SEED_STAGE,
    Action,
    CountUnit,
)
from cucumber.references.lists import LIST_RULES, ListName, storable
from cucumber.references.models import (
    ContainerType,
    Genus,
    Location,
    MediaCode,
    MediaComponent,
    MediaUnit,
    Reason,
    ReasonList,
    SaleChannel,
    Stage,
)

TABLES: dict[ListName, type[models.Model]] = {
    ListName.STAGES: Stage,
    ListName.MEDIA_CODES: MediaCode,
    ListName.LOCATIONS: Location,
    ListName.GENERA: Genus,
    ListName.CONTAINER_TYPES: ContainerType,
    ListName.SALE_CHANNELS: SaleChannel,
    ListName.MEDIA_COMPONENTS: MediaComponent,
    ListName.MEDIA_UNITS: MediaUnit,
}
FIXED: dict[ListName, type[models.TextChoices]] = {
    ListName.ACTIONS: Action,
    ListName.COUNT_UNITS: CountUnit,
}
# The label column is `name` on genera only.
LABEL_COLUMN = {ListName.GENERA: "name"}
OTHER = "Other"  # the reason listed last


@dataclass(frozen=True)
class Item:
    code: str
    label: str  # a genus's name
    active: bool
    sort_order: int | None = None  # stages only
    subculture_days: int | None = None  # stages only (U2.2)


def fixed_items(name: ListName) -> tuple[Item, ...]:
    """A fixed list's values, in the order `fixed.py` gives them; all active."""
    return tuple(Item(value, label, True) for value, label in FIXED[name].choices)


def label_column(name: ListName) -> str:
    return LABEL_COLUMN.get(name, "label")


def manager(name: ListName) -> models.Manager[models.Model]:
    return TABLES[name]._default_manager


def rows(name: ListName) -> models.QuerySet[models.Model, tuple[Any, ...]]:
    """The list's rows as `Item` arguments: code, label, active (and, for stages,
    order and days)."""
    extra = ("sort_order", "default_subculture_days") if name is ListName.STAGES else ()
    return manager(name).values_list("code", label_column(name), "active", *extra)


def order_column(name: ListName) -> str:
    """`sort_order`, `code` or the label column (design §3.1)."""
    order = LIST_RULES[name].order
    return label_column(name) if order == "label" else order


def active_items(name: ListName) -> tuple[Item, ...]:
    """A dropdown's items: active only, in the list's order (AC2, AC13). One query."""
    if name in FIXED:
        return fixed_items(name)
    found = rows(name).filter(active=True).order_by(order_column(name), "code")
    return tuple(Item(*row) for row in found)


def all_items(name: ListName) -> dict[str, Item]:
    """Every item by code, switched off or not, in the list's order (U0.10a AC9).

    For pages that show many rows. One query; none for a fixed list. The
    reserved stages (no place in the order) come last, by code.
    """
    if name in FIXED:
        found: Iterable[Item] = fixed_items(name)
    else:
        order = F(order_column(name)).asc(nulls_last=True)
        found = (Item(*row) for row in rows(name).order_by(order, "code"))
    return {each.code: each for each in found}


def active_reasons(applies_to: ReasonList) -> tuple[Item, ...]:
    """The active reasons of one list, by label, "Other" last (U0.10a §7.3).

    One query.
    """
    found = Reason.objects.filter(applies_to=applies_to, active=True)
    reasons = (
        Item(code, label, True) for code, label in found.values_list("code", "label")
    )
    return tuple(
        sorted(reasons, key=lambda reason: (reason.label == OTHER, reason.label))
    )


def item(name: ListName, code: str) -> Item | None:
    """One item by code, switched off or not (AC13: old records still read).

    The code is matched in its exact letter case.
    """
    if name in FIXED:
        return next((found for found in fixed_items(name) if found.code == code), None)
    if not storable(code):
        return None  # no list holds it (G4 M1)
    row = rows(name).filter(code=code).first()
    return None if row is None else Item(*row)


def check_active(name: ListName, *codes: str) -> None:
    """For a write: every code is on the list and active, or Refused.

    `list_item_unknown`, then `list_item_inactive`, whatever order the codes
    are given in. One query for all codes; none for a fixed list.
    """
    if name in FIXED:
        active = {value: True for value in FIXED[name].values}
    else:
        found = manager(name).filter(code__in={c for c in codes if storable(c)})
        active = dict(found.values_list("code", "active"))
    if any(code not in active for code in codes):
        raise refuse("list_item_unknown")
    if not all(active[code] for code in codes):
        raise refuse("list_item_inactive")


def stage_at_or_after(code: str, than: str) -> bool:
    """Is stage `code` at or after `than` in the sort order (AC2)?

    A switched-off stage keeps its place. False for a stage with no place in
    the order (reserved). `list_item_unknown` for a code that is not a stage
    (G2 Q-C), so a typo in a constant fails loudly. One query.
    """
    stages = Stage.objects.filter(code__in={c for c in (code, than) if storable(c)})
    places = dict(stages.values_list("code", "sort_order"))
    if code not in places or than not in places:
        raise refuse("list_item_unknown")
    place, than_place = places[code], places[than]
    if place is None or than_place is None:
        return False
    return place >= than_place


def stages_from(code: str) -> frozenset[str]:
    """Every stage at or after `code` in the sort order (U5.2 F4).

    The same answer as `stage_at_or_after`, for all stages at once: a reserved
    stage is never in it; `list_item_unknown` for a code that is not a stage.
    One query.
    """
    stages = all_items(ListName.STAGES)
    if code not in stages:
        raise refuse("list_item_unknown")
    place = stages[code].sort_order
    if place is None:
        return frozenset()
    return frozenset(
        each.code
        for each in stages.values()
        if each.sort_order is not None and each.sort_order >= place
    )


def needs_medium(location_code: str, stage_code: str | None) -> bool:
    """A new batch needs a medium: in the Lab, at a stage, not `S0`, before P4
    (U1.7 F11). Used by the Start page and the Transfer page."""
    if location_code != Location.LAB or stage_code in (None, SEED_STAGE):
        return False
    return not stage_at_or_after(stage_code, MEDIUM_UNTIL_STAGE)
