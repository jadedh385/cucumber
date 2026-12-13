"""Contamination and output, worked out from events (U5.1a design §4.2). No
writes.

A line's table and the batches behind it come from the same call, so they
can't disagree (AC7).
"""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum

from django.contrib.auth.models import User
from django.db.models import BooleanField, ExpressionWrapper, Q
from django.http import Http404

from cucumber.accounts.permissions import (
    NotAllowed,
    Permission,
    may,
    require,
    standing,
)
from cucumber.batches.in_plants import batch_basis
from cucumber.batches.media_results import (
    BatchCounted,
    batches_with,
    medium_roots,
    percent,
)
from cucumber.batches.models import BatchOrigin
from cucumber.core.dates import BANGKOK, bangkok_today, iso_week
from cucumber.events.models import Action, Event
from cucumber.events.projection import Effective
from cucumber.events.totals import midnight
from cucumber.events.writing import IMPORTED_NOTE_START
from cucumber.ids.formats import plant_id

DEFAULT_WEEKS = 12  # Q3: this ISO week and the 11 before it


@dataclass(frozen=True)
class Period:
    """Bangkok dates, both inclusive; None means no limit on that side."""

    first: date | None
    last: date | None

    def holds(self, day: date) -> bool:
        return (self.first is None or day >= self.first) and (
            self.last is None or day <= self.last
        )


def last_weeks() -> Period:
    """The dates the page opens on: a Monday to today (F6)."""
    today = bangkok_today()
    monday = today - timedelta(days=today.weekday(), weeks=DEFAULT_WEEKS - 1)
    return Period(monday, today)


class By(StrEnum):
    """One per table."""

    PLANT = "plant"
    MEDIUM = "medium"
    WEEK = "week"
    STAFF = "staff"
    OUTPUT = "output"


@dataclass(frozen=True)
class MetricBatch:
    """One medium-root batch, with what the tables group it by."""

    counted: BatchCounted
    plant_pk: int
    plant_label: str
    media_code: str
    staff_id: int
    imported: bool
    made: int  # 0 unless a subculture child (F5); in `counted.count_unit`


@dataclass(frozen=True)
class Cell:
    """One line of a table."""

    key: str
    count_unit: str
    batches: int
    still_open: int
    put_on: int
    contaminated: int
    percent: Decimal | None
    made: int
    is_estimate: bool = False  # any batch behind it used a number (U5.8a F5)


@dataclass(frozen=True)
class Scope:
    """What the dashboard narrows to (U5.3 F4): one plant, and "Just me"."""

    plant_pk: int | None = None
    is_mine: bool = False


EVERYTHING = Scope()


def scoped(
    by_user: User, found: Iterable[MetricBatch], scope: Scope
) -> tuple[MetricBatch, ...]:
    """`found` narrowed to `scope`; "Just me" keeps `by_user`'s own, never an
    imported batch (U5.3 F4, F6)."""
    mine = mine_of(by_user) if scope.is_mine else None
    return tuple(
        each
        for each in found
        if scope.plant_pk in (None, each.plant_pk)
        and (mine is None or (each.staff_id == mine and not each.imported))
    )


def mine_of(by_user: User) -> int:
    """Whose figures "Just me" reads: always `by_user`'s, if their role has
    figures of its own; else refused (U5.3 F6, AC12)."""
    role = require(by_user, Permission.VIEW_DASHBOARDS).role
    if not may(role, Permission.VIEW_OWN_STAFF_CONTAMINATION):
        raise NotAllowed("role_not_allowed")
    return by_user.pk


def metric_batches(
    by_user: User, by: By, period: Period, scope: Scope = EVERYTHING
) -> tuple[MetricBatch, ...]:
    """The batches `by`'s table counts, oldest entry first, as `by_user` may
    see them."""
    if scope.is_mine:
        mine_of(by_user)  # refused before anything is read (U5.3 F6)
    if by is By.STAFF:
        only = staff_seen(by_user)
        found = tuple(
            each
            for each in counted_in(period)
            if not each.imported and only in (None, each.staff_id)
        )
    else:
        require(by_user, Permission.VIEW_DASHBOARDS)
        found = counted_in(period)
        if by is By.OUTPUT:
            found = made_some(found)
    return found if scope == EVERYTHING else scoped(by_user, found, scope)


def made_some(found: Iterable[MetricBatch]) -> tuple[MetricBatch, ...]:
    """What the Output table counts."""
    return tuple(each for each in found if each.made > 0)


def staff_seen(by_user: User) -> int | None:
    """Whose staff lines `by_user` may see: None for everyone's (F7)."""
    role = require(by_user, Permission.VIEW_DASHBOARDS).role
    if may(role, Permission.VIEW_STAFF_CONTAMINATION):
        return None
    if may(role, Permission.VIEW_OWN_STAFF_CONTAMINATION):
        return by_user.pk
    raise NotAllowed("role_not_allowed")


def may_see_staff(user: User) -> bool:
    found = standing(user)
    return found.is_active and (
        may(found.role, Permission.VIEW_STAFF_CONTAMINATION)
        or may(found.role, Permission.VIEW_OWN_STAFF_CONTAMINATION)
    )


def counted_in(period: Period) -> tuple[MetricBatch, ...]:
    """Every medium-root batch whose medium entry is dated in `period`."""
    entries: dict[int, Effective] = {}  # by event id, filled as they are wanted

    def wanted(entry: Effective) -> bool:
        inside = period.holds(entry.occurred_at.astimezone(BANGKOK).date())
        if inside:
            entries[entry.id] = entry
        return inside

    candidates = batches_with(**event_bounds(period))
    counted = {each.batch_id: each for each in medium_roots(candidates, wanted, {})}
    rows = {
        batch_id: (entries[event_id], staff_id, imported)
        for event_id, batch_id, staff_id, imported in Event.objects.filter(
            pk__in=entries.keys()
        )
        .annotate(
            imported=ExpressionWrapper(
                # only Intakes: the importer writes nothing else
                Q(action=Action.INTAKE, note__startswith=IMPORTED_NOTE_START),
                output_field=BooleanField(),
            )
        )
        .values_list("id", "batch_id", "staff_id", "imported")
    }
    found = []
    for batch_id, each in counted.items():
        batch = candidates[batch_id]
        entry, staff_id, imported = rows[batch_id]
        output = (
            batch.origin == BatchOrigin.SUBCULTURE and entry.action == Action.INTAKE
        )
        figure = batch_basis(batch)
        found.append(
            MetricBatch(
                counted=each,
                plant_pk=batch.plant_id,
                plant_label=f"{batch.plant.sku_id or plant_id(batch.plant_id)}"
                f" · {batch.plant.full_name}",
                media_code=entry.media_code or "",
                staff_id=staff_id,
                imported=bool(imported),
                made=figure.of(entry.qty_in) if output else 0,
            )
        )
    return tuple(found)


def event_bounds(period: Period) -> dict[str, object]:
    """One event row that could be a medium entry in `period`: a superset of
    the effective entries, as a correction is a row too (F10)."""
    bounds: dict[str, object] = {
        "events__media_code__gt": "",
        "events__qty_in__gt": 0,
    }
    if period.first is not None:
        bounds["events__occurred_at__gte"] = midnight(period.first)
    if period.last is not None:
        bounds["events__occurred_at__lt"] = midnight(period.last + timedelta(days=1))
    return bounds


def key_of(each: MetricBatch, by: By) -> str:
    match by:
        case By.PLANT:
            return str(each.plant_pk)
        case By.MEDIUM:
            return each.media_code
        case By.STAFF:
            return str(each.staff_id)
        case By.WEEK | By.OUTPUT:
            return iso_week(each.counted.entered_on)


def cells(batches: Iterable[MetricBatch], by: By) -> tuple[Cell, ...]:
    """One line per key and count unit (AC5): plants by label, weeks newest
    first, else by key; never by a figure (F9). Pure."""
    groups: defaultdict[tuple[str, str], list[MetricBatch]] = defaultdict(list)
    for each in batches:
        groups[key_of(each, by), each.counted.count_unit].append(each)

    def place(group: tuple[str, str]) -> str:
        return groups[group][0].plant_label if by is By.PLANT else group[0]

    by_unit = sorted(groups, key=lambda group: group[1])
    newest_first = by in (By.WEEK, By.OUTPUT)
    return tuple(
        cell(*group, groups[group])
        for group in sorted(by_unit, key=place, reverse=newest_first)
    )


def cell(key: str, count_unit: str, batches: list[MetricBatch]) -> Cell:
    put_on = sum(each.counted.put_on for each in batches)
    contaminated = sum(each.counted.contaminated for each in batches)
    return Cell(
        key=key,
        count_unit=count_unit,
        batches=len(batches),
        still_open=sum(each.counted.is_open for each in batches),
        put_on=put_on,
        contaminated=contaminated,
        percent=percent(contaminated, put_on, len(batches)),
        made=sum(each.made for each in batches),
        is_estimate=any(each.counted.is_estimate for each in batches),
    )


def behind(
    by_user: User,
    by: By,
    period: Period,
    key: str,
    unit: str,
    scope: Scope = EVERYTHING,
) -> tuple[MetricBatch, ...]:
    """The batches behind one line. Another person's staff line is refused
    before anything is read (F7); a line that isn't there is a 404."""
    if by is By.STAFF and staff_seen(by_user) is not None and key != str(by_user.pk):
        raise NotAllowed("role_not_allowed")
    found = tuple(
        each
        for each in metric_batches(by_user, by, period, scope)
        if (key_of(each, by), each.counted.count_unit) == (key, unit)
    )
    if not found:
        raise Http404
    return found
