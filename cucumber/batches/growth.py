"""Multiplication, stages and weeks to saleable, worked out from events (U5.1b
design §4.2). No writes.

The family tree and the stage events are each read once and walked in memory.
Stock moved apart (a split or quarantine child, or a Transfer child that starts
at its parent's stage) is part of its parent in the stage figures (F7).
"""

from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum
from statistics import median
from typing import Any

from django.contrib.auth.models import User
from django.http import Http404

from cucumber.accounts.permissions import Permission, require
from cucumber.batches.in_plants import Basis, basis
from cucumber.batches.media_results import MIN_BATCHES, percent
from cucumber.batches.metrics import Period
from cucumber.batches.models import Batch, BatchOrigin, BatchStatus
from cucumber.core.dates import BANGKOK
from cucumber.events.models import Action, Event
from cucumber.events.projection import Effective
from cucumber.events.totals import first_intakes, sessions, stage_events
from cucumber.events.writing import IMPORTED_NOTE_START
from cucumber.ids.formats import batch_short_name, plant_label
from cucumber.references.fixed import SALEABLE_STAGE
from cucumber.references.models import Stage

DAYS_A_WEEK = 7
SET_APART = (BatchOrigin.SPLIT, BatchOrigin.QUARANTINE)  # no medium of their own

NODE_COLUMNS = (
    "id", "parent_batch_id", "origin", "count_unit", "status",
    "plant_id", "plant__sku_id", "plant__full_name", "plant_seq",
    "stage_id", "plants_per_vessel",
)  # fmt: skip

Moment = tuple[datetime, int]  # (`occurred_at`, event id): the events' order


class Growth(StrEnum):
    """One per table; apart from `metrics.By`, whose lines are other things."""

    FACTOR = "factor"
    STAGE = "stage"
    SALEABLE = "saleable"


class StayEnd(StrEnum):
    FINISHED = "finished"  # the batch itself moved on, so it has days (F9)
    RUNNING = "running"
    ENDED = "ended"  # without a time


class LineEnd(StrEnum):
    ARRIVED = "arrived"
    NOT_YET = "not_yet"
    ENDED = "ended"  # nothing left open, never saleable


@dataclass(frozen=True)
class SessionCounted:
    """One subculture session whose children count the parent's unit (F1, F2).
    `count_unit` is the parent's reported unit; `used` and `made` are counted
    with the parent's basis (U5.8a F7)."""

    event_id: int  # the subculture event
    batch_id: int  # the parent
    shown_id: str
    plant_pk: int
    plant_label: str
    count_unit: str
    day: date
    used: int
    made: int
    cycle_days: int | None  # None: no put-on date, or an imported one (F5, F14)
    is_estimate: bool = False  # the parent's plants-per-vessel was used


@dataclass(frozen=True)
class Stay:
    """One batch in one stage, from the first time it entered (F7–F10)."""

    batch_id: int
    shown_id: str
    stage: str
    rank: int  # the stage's `sort_order`
    entered_on: date
    moved_on: date | None  # the batch or a descendant first reached higher
    end: StayEnd
    days: int | None  # only when FINISHED
    is_open: bool  # the batch or a descendant is
    plant_pk: int


@dataclass(frozen=True)
class LineCounted:
    """One Intake batch and everything descended from it (F12, F13)."""

    batch_id: int  # the top
    shown_id: str
    plant_pk: int
    plant_label: str
    started_on: date
    end: LineEnd
    saleable_on: date | None
    saleable_batch_id: int | None
    saleable_shown_id: str | None
    days: int | None  # only when ARRIVED


@dataclass(frozen=True)
class FactorCell:
    key: str  # str(plant_pk)
    count_unit: str
    sessions: int
    used: int
    made: int
    factor: Decimal | None  # None below MIN_BATCHES sessions
    with_cycle: int
    cycle_days: Decimal | None  # median; None below MIN_BATCHES with a cycle
    is_estimate: bool = False  # any session behind it is (U5.8a F5)


@dataclass(frozen=True)
class StageCell:
    key: str  # the stage code
    entered: int
    moved_on: int
    still_open: int  # not moved on, and open
    percent: Decimal | None  # None below MIN_BATCHES entered
    finished: int
    running: int
    ended: int
    median_days: Decimal | None  # None below MIN_BATCHES finished


@dataclass(frozen=True)
class SaleableCell:
    key: str  # str(plant_pk)
    lines: int
    arrived: int
    not_yet: int
    ended: int
    median_weeks: Decimal | None  # None below MIN_BATCHES arrived


Counted = SessionCounted | Stay | LineCounted


@dataclass(frozen=True)
class Node:
    """One batch in the family tree."""

    batch_id: int
    parent_id: int | None
    origin: str
    count_unit: str
    is_open: bool
    plant_pk: int
    plant_label: str
    shown_id: str
    stage_id: str | None
    plants_per_vessel: int | None

    @property
    def basis(self) -> Basis:
        return basis(self.count_unit, self.stage_id, self.plants_per_vessel)


@dataclass(frozen=True)
class Reach:
    """A batch arriving at a ranked stage."""

    at: Moment
    rank: int
    batch_id: int


@dataclass(frozen=True)
class Family:
    nodes: dict[int, Node]
    children: dict[int, tuple[int, ...]]
    events: dict[int, tuple[Effective, ...]]  # `stage_events`
    intakes: dict[int, Effective]  # `first_intakes`
    imported: frozenset[int]  # batches imported from V.2


def moment(event: Effective) -> Moment:
    return (event.occurred_at, event.id)


def day_of(when: datetime) -> date:
    return when.astimezone(BANGKOK).date()


def read_family(plant_id: int | None = None, top_id: int | None = None) -> Family:
    """Four queries, however many batches there are. With `plant_id` only that
    plant's batches; with `top_id` too, only that batch and what descends from
    it (U2.1 F3). Never pass a partial family to `factors()`, which reads every
    session and would miss nodes."""
    found = Batch.objects.order_by("id").values_list(*NODE_COLUMNS)
    if plant_id is not None:
        found = found.filter(plant_id=plant_id)
    wanted = list(found) if top_id is None else descendants(list(found), top_id)
    nodes = {}
    children: defaultdict[int, list[int]] = defaultdict(list)
    for pk, parent, origin, unit, status, plant, sku, name, seq, stage, per in wanted:
        nodes[pk] = Node(
            pk, parent, origin, unit, status == BatchStatus.OPEN, plant,
            f"{plant_label(sku, plant)} · {name}", batch_short_name(sku, plant, seq),
            stage, per,
        )  # fmt: skip
        if parent is not None:
            children[parent].append(pk)
    kept = None if plant_id is None and top_id is None else list(nodes)
    imported = Event.objects.filter(
        action=Action.INTAKE, note__startswith=IMPORTED_NOTE_START
    )
    if kept is not None:
        imported = imported.filter(batch_id__in=kept)
    return Family(
        nodes,
        {pk: tuple(found) for pk, found in children.items()},
        stage_events(kept),
        first_intakes(kept),
        frozenset(imported.values_list("batch_id", flat=True)),
    )


def descendants(rows: list[tuple[Any, ...]], top_id: int) -> list[tuple[Any, ...]]:
    """The rows of `top_id` and what descends from it, in the order read."""
    below: defaultdict[int, list[int]] = defaultdict(list)
    for row in rows:
        if row[1] is not None:
            below[row[1]].append(row[0])
    wanted = [top_id]
    for pk in wanted:  # grows as it is walked
        wanted.extend(below.get(pk, ()))
    keep = set(wanted)
    return [row for row in rows if row[0] in keep]


# --------------------------------------------------------- multiplication


def put_on_before(
    family: Family, batch_id: int, before: Moment
) -> tuple[date, int] | None:
    """The day of the medium entry as of `before`, and whose it is; a split or
    quarantine child with none uses its parent's as it was set apart (F5)."""
    node = family.nodes[batch_id]
    for event in reversed(family.events.get(batch_id, ())):
        if event.qty_in and event.media_code and moment(event) < before:
            return day_of(event.occurred_at), batch_id
    apart = family.intakes.get(batch_id)
    if node.origin not in SET_APART or node.parent_id is None or apart is None:
        return None
    return put_on_before(family, node.parent_id, moment(apart))


def cycle_of(family: Family, batch_id: int, taken: Effective) -> int | None:
    found = put_on_before(family, batch_id, moment(taken))
    if found is None or {batch_id, found[1]} & family.imported:
        return None
    return (day_of(taken.occurred_at) - found[0]).days


def factors(
    by_user: User, period: Period, family: Family | None = None
) -> tuple[SessionCounted, ...]:
    """The same-unit sessions subcultured in `period`, oldest first. A
    `family` already read is used, not read again (U5.3 F3)."""
    require(by_user, Permission.VIEW_DASHBOARDS)
    taken = sessions(period.first, period.last)
    family = family or read_family()
    found = []
    for each in taken:
        if each.event.qty_out == 0:
            continue  # cuttings use no unit (U5.11 F4)
        parent = family.nodes[each.batch_id]
        children = [family.nodes[child] for child, _ in each.made]
        if {child.count_unit for child in children} != {parent.count_unit}:
            continue  # F2; a germination too (F3)
        figure = parent.basis
        if {child.basis.unit for child in children} != {figure.unit}:
            continue  # an S0 parent with P-stage children (U5.8a F7)
        found.append(
            SessionCounted(
                each.event.id,
                parent.batch_id,
                parent.shown_id,
                parent.plant_pk,
                parent.plant_label,
                figure.unit,
                day_of(each.event.occurred_at),
                figure.of(each.event.qty_out),
                figure.of(sum(qty for _, qty in each.made)),
                cycle_of(family, parent.batch_id, each.event),
                figure.is_estimate,
            )
        )
    return tuple(found)


# ------------------------------------------------- stages and saleable


def stage_ranks() -> dict[str, int]:
    found = Stage.objects.values_list("code", "sort_order")
    return {code: order for code, order in found if order is not None}


def saleable_rank(ranks: dict[str, int]) -> int | None:
    """None when saleable has no place in the order (retired, no sort_order)."""
    return ranks.get(SALEABLE_STAGE)


def stage_at(family: Family, batch_id: int, before: Moment | None = None) -> str | None:
    """The batch's stage as of `before`; None for now."""
    return next(
        (
            event.stage_to
            for event in reversed(family.events.get(batch_id, ()))
            if event.stage_to and (before is None or moment(event) < before)
        ),
        None,
    )


def entry_into_stage(family: Family, batch_id: int) -> Effective | None:
    """The first event that gave the batch a stage."""
    return next(
        (event for event in family.events.get(batch_id, ()) if event.stage_to), None
    )


def is_moved_apart(family: Family, node: Node) -> bool:
    """The same stock as its parent, set apart (F7)."""
    if node.parent_id is None:
        return False
    if node.origin in SET_APART:
        return True
    entry = entry_into_stage(family, node.batch_id)
    return (
        node.origin == BatchOrigin.TRANSFER
        and entry is not None
        and entry.stage_to == stage_at(family, node.parent_id, moment(entry))
    )


def tops_down(family: Family) -> list[int]:
    """Every batch, each after its parent."""
    order = [pk for pk, node in family.nodes.items() if node.parent_id is None]
    for batch_id in order:  # grows as it is walked
        order.extend(family.children.get(batch_id, ()))
    return order


def subtrees(
    family: Family, order: Sequence[int], ranks: dict[str, int]
) -> tuple[dict[int, list[Reach]], dict[int, bool]]:
    """By batch, itself and its descendants: every arrival at a ranked stage,
    oldest first, and whether any is open. One pass from the leaves up."""
    # shortcut: each arrival is copied up to every ancestor; if G5 timing on deep
    # families is over 2 s, keep only the latest arrival per rank and batch.
    reached: dict[int, list[Reach]] = {}
    is_open: dict[int, bool] = {}
    for batch_id in reversed(order):
        below = family.children.get(batch_id, ())
        own = [
            Reach(moment(event), ranks[event.stage_to], batch_id)
            for event in family.events.get(batch_id, ())
            if event.stage_to in ranks
        ]
        for child in below:
            own.extend(reached[child])
        reached[batch_id] = sorted(own, key=lambda reach: reach.at)
        is_open[batch_id] = family.nodes[batch_id].is_open or any(
            is_open[child] for child in below
        )
    return reached, is_open


def first_higher(found: Iterable[Reach], after: Moment, rank: int) -> date | None:
    return next(
        (day_of(r.at[0]) for r in found if r.at > after and r.rank > rank), None
    )


def stock_of(family: Family, apart: set[int], batch_id: int) -> list[int]:
    """The batch and everything moved apart from it."""
    stock = [batch_id]
    for each in stock:  # grows as it is walked
        stock.extend(c for c in family.children.get(each, ()) if c in apart)
    return stock


def own_moves(
    family: Family, apart: set[int], stock: list[int], ranks: dict[str, int]
) -> list[Reach]:
    """What finishes a stay (F9): the stock's own stage changes, and the stage
    each direct child starts at."""
    found = [
        (event, batch_id)
        for batch_id in stock
        for event in family.events.get(batch_id, ())
        if event.stage_to
    ]
    for batch_id in stock:
        for child in family.children.get(batch_id, ()):
            entry = entry_into_stage(family, child)
            if child not in apart and entry is not None:
                found.append((entry, child))
    return sorted(
        (
            Reach(moment(event), ranks[event.stage_to], batch_id)
            for event, batch_id in found
            if event.stage_to in ranks
        ),
        key=lambda reach: reach.at,
    )


def batch_stays(
    family: Family, apart: set[int], batch_id: int, ranks: dict[str, int],
    reached: list[Reach], is_open: bool,
) -> list[tuple[Moment, Stay]]:  # fmt: skip
    """One stay for each stage the batch entered, but the highest."""
    node = family.nodes[batch_id]
    stock = stock_of(family, apart, batch_id)
    moves = own_moves(family, apart, stock, ranks)
    running = {stage_at(family, each) for each in stock if family.nodes[each].is_open}
    entered: dict[str, Moment] = {}
    for event in family.events.get(batch_id, ()):
        if event.stage_to in ranks and ranks[event.stage_to] < max(ranks.values()):
            entered.setdefault(event.stage_to, moment(event))
    found = []
    for stage, at in entered.items():
        finished = first_higher(moves, at, ranks[stage])
        started = day_of(at[0])
        if finished is not None:
            end = StayEnd.FINISHED
        else:
            end = StayEnd.RUNNING if stage in running else StayEnd.ENDED
        stay = Stay(
            batch_id,
            node.shown_id,
            stage,
            ranks[stage],
            started,
            first_higher(reached, at, ranks[stage]),
            end,
            None if finished is None else (finished - started).days,
            is_open,
            node.plant_pk,
        )
        found.append((at, stay))
    return found


def native_batches(family: Family, order: Sequence[int]) -> list[int]:
    """`order` without the lines imported from V.2 (F14)."""
    left_out: set[int] = set()
    for batch_id in order:
        if batch_id in family.imported or family.nodes[batch_id].parent_id in left_out:
            left_out.add(batch_id)
    return [batch_id for batch_id in order if batch_id not in left_out]


def stays(
    by_user: User, period: Period, family: Family | None = None
) -> tuple[Stay, ...]:
    """The stays entered in `period`, oldest first; none at the highest stage.
    A `family` already read is used, not read again (U5.3 F3)."""
    require(by_user, Permission.VIEW_DASHBOARDS)
    family, ranks = family or read_family(), stage_ranks()
    order = tops_down(family)
    reached, is_open = subtrees(family, order, ranks)
    apart = {pk for pk, node in family.nodes.items() if is_moved_apart(family, node)}
    found = [
        stay
        for batch_id in native_batches(family, order)
        if batch_id not in apart
        for stay in batch_stays(
            family, apart, batch_id, ranks, reached[batch_id], is_open[batch_id]
        )
    ]
    return tuple(
        stay
        for _, stay in sorted(found, key=lambda pair: pair[0])
        if period.holds(stay.entered_on)
    )


def line_of(
    family: Family, top: Node, start: Effective, arrival: Reach | None, is_open: bool
) -> LineCounted:
    started = day_of(start.occurred_at)
    if arrival is None:
        end = LineEnd.NOT_YET if is_open else LineEnd.ENDED
        return LineCounted(
            top.batch_id, top.shown_id, top.plant_pk, top.plant_label,
            started, end, None, None, None, None,
        )  # fmt: skip
    there = day_of(arrival.at[0])
    return LineCounted(
        top.batch_id, top.shown_id, top.plant_pk, top.plant_label, started,
        LineEnd.ARRIVED, there, arrival.batch_id,
        family.nodes[arrival.batch_id].shown_id, (there - started).days,
    )  # fmt: skip


def lines(by_user: User, period: Period) -> tuple[LineCounted, ...]:
    """The lines started in `period`, oldest first."""
    require(by_user, Permission.VIEW_DASHBOARDS)
    family, ranks = read_family(), stage_ranks()
    order = tops_down(family)
    reached, is_open = subtrees(family, order, ranks)
    saleable = ranks[SALEABLE_STAGE]
    found = []
    for batch_id in native_batches(family, order):
        top = family.nodes[batch_id]
        start = family.intakes.get(batch_id)
        if top.parent_id is not None or start is None:
            continue
        if ranks.get(start.stage_to or "", saleable - 1) >= saleable:  # F13
            continue
        if period.holds(day_of(start.occurred_at)):
            arrival = next((r for r in reached[batch_id] if r.rank >= saleable), None)
            line = line_of(family, top, start, arrival, is_open[batch_id])
            found.append((moment(start), line))
    return tuple(line for _, line in sorted(found, key=lambda pair: pair[0]))


# ------------------------------------------------------------ the lines


def grouped[K, V](found: Iterable[V], key: Callable[[V], K]) -> dict[K, list[V]]:
    groups: defaultdict[K, list[V]] = defaultdict(list)
    for each in found:
        groups[key(each)].append(each)
    return dict(groups)


def typical(values: Sequence[int]) -> Decimal | None:
    """The median, from `MIN_BATCHES` values."""
    if len(values) < MIN_BATCHES:
        return None
    return Decimal(median(Decimal(value) for value in values))


def one_decimal(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


def weeks(days: Decimal | int) -> Decimal:
    return one_decimal(Decimal(days) / DAYS_A_WEEK)


def factor_cells(sessions: Iterable[SessionCounted]) -> tuple[FactorCell, ...]:
    """By plant label, then count unit. Pure."""
    groups = grouped(sessions, lambda s: (s.plant_label, s.plant_pk, s.count_unit))
    return tuple(
        factor_cell(str(plant), unit, groups[label, plant, unit])
        for label, plant, unit in sorted(groups)
    )


def factor_cell(key: str, unit: str, found: list[SessionCounted]) -> FactorCell:
    used = sum(each.used for each in found)
    made = sum(each.made for each in found)
    cycles = [each.cycle_days for each in found if each.cycle_days is not None]
    shown = len(found) >= MIN_BATCHES and used > 0
    factor = one_decimal(Decimal(made) / used) if shown else None
    return FactorCell(
        key,
        unit,
        len(found),
        used,
        made,
        factor,
        len(cycles),
        typical(cycles),
        any(each.is_estimate for each in found),
    )


def stage_cells(found: Iterable[Stay]) -> tuple[StageCell, ...]:
    """In stage order. Pure."""
    groups = grouped(found, lambda s: (s.rank, s.stage))
    return tuple(stage_cell(key[1], groups[key]) for key in sorted(groups))


def stage_cell(key: str, found: list[Stay]) -> StageCell:
    moved = sum(each.moved_on is not None for each in found)
    days = [each.days for each in found if each.days is not None]
    return StageCell(
        key=key,
        entered=len(found),
        moved_on=moved,
        still_open=sum(each.moved_on is None and each.is_open for each in found),
        percent=percent(moved, len(found), len(found)),
        finished=len(days),
        running=sum(each.end == StayEnd.RUNNING for each in found),
        ended=sum(each.end == StayEnd.ENDED for each in found),
        median_days=typical(days),
    )


def saleable_cells(found: Iterable[LineCounted]) -> tuple[SaleableCell, ...]:
    """By plant label. Pure."""
    groups = grouped(found, lambda line: (line.plant_label, line.plant_pk))
    return tuple(saleable_cell(str(key[1]), groups[key]) for key in sorted(groups))


def saleable_cell(key: str, found: list[LineCounted]) -> SaleableCell:
    days = [each.days for each in found if each.days is not None]
    middle = typical(days)
    return SaleableCell(
        key=key,
        lines=len(found),
        arrived=len(days),
        not_yet=sum(each.end == LineEnd.NOT_YET for each in found),
        ended=sum(each.end == LineEnd.ENDED for each in found),
        median_weeks=None if middle is None else weeks(middle),
    )


def key_and_unit(each: Counted) -> tuple[str, str]:
    match each:
        case SessionCounted():
            return str(each.plant_pk), each.count_unit
        case Stay():
            return each.stage, ""
        case LineCounted():
            return str(each.plant_pk), ""


READS: dict[Growth, Callable[[User, Period], tuple[Counted, ...]]] = {
    Growth.FACTOR: factors,
    Growth.STAGE: stays,
    Growth.SALEABLE: lines,
}


def behind(
    by_user: User,
    by: Growth,
    period: Period,
    key: str,
    unit: str,
    plant_pk: int | None = None,
) -> tuple[Counted, ...]:
    """What is behind one line; a line that isn't there is a 404. `unit` is
    empty but for FACTOR. `plant_pk` keeps one plant's (U5.3 F4)."""
    found = tuple(
        each
        for each in READS[by](by_user, period)
        if key_and_unit(each) == (key, unit) and plant_pk in (None, each.plant_pk)
    )
    if not found:
        raise Http404
    return found
