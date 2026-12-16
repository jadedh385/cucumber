"""One culture line: its stages, contamination and open batches (U2.1 design
§4.2). Reads only; nothing is written.

The stage dates are U5.1b's (`growth.subtrees`), so this page and the growth
page cannot disagree.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from typing import NamedTuple

from django.contrib.auth.models import User
from django.db.models import Q, Subquery
from django.http import Http404

from cucumber.accounts.permissions import Permission, require
from cucumber.batches.growth import (
    Family,
    Reach,
    day_of,
    moment,
    read_family,
    saleable_rank,
    stage_ranks,
    subtrees,
    tops_down,
)
from cucumber.batches.models import Batch, BatchOrigin, BatchStatus
from cucumber.core.dates import BANGKOK
from cucumber.events.models import Action, Event
from cucumber.events.projection import Effective, count_differences

THROWN = (Action.CONTAMINATION, Action.LOSS)
LOG_ACTIONS = (Action.CONTAMINATION, Action.QUARANTINE, Action.RELEASE, Action.LOSS)


@dataclass(frozen=True)
class StageReached:
    """One per ranked stage the line reached."""

    stage: str
    on: date
    batch_id: int  # the batch that got there first
    days_from_previous: int | None  # None for the first, or when it came first (F2)


@dataclass(frozen=True)
class Contaminated:
    """One row of the contamination log (F10)."""

    event_id: int
    batch_id: int
    action: str  # contamination, quarantine, release, loss
    child_id: int | None  # the batch a quarantine made
    on: datetime
    qty: int  # effective qty_out (0 for a release)
    unit: str  # the batch's count_unit
    reason: str  # "" when none
    note: str


@dataclass(frozen=True)
class Line:
    top_id: int
    batch_ids: tuple[int, ...]  # top first, then parent before child
    started_on: date | None  # the top's first effective Intake; None when voided
    stages: tuple[StageReached, ...]
    days_to_saleable: int | None  # `growth.lines()`'s rule (F2); None if not (yet)
    contaminated: tuple[Contaminated, ...]  # oldest first
    is_imported: bool
    is_voided: bool
    # By event id, from the events already read: the timeline's counts say
    # how far off they were without reading them again.
    count_differences: dict[int, int]


@dataclass(frozen=True)
class LineRow:
    """One row of the plant page's Lines table (F12)."""

    top_id: int
    started_on: date
    furthest_stage: str
    open_batches: int
    thrown_away: dict[str, int]  # by count unit


class PlantBatch(NamedTuple):
    id: int
    parent_id: int | None
    plant_id: int
    status: str


def plant_batches_of(batch_id: int) -> list[PlantBatch]:
    """Every batch of the plant `batch_id` belongs to, in one query; none when
    there is no such batch."""
    own_plant = Batch.objects.filter(pk=batch_id).values("plant_id")[:1]
    found = Batch.objects.filter(plant_id=Subquery(own_plant)).values_list(
        "id", "parent_batch_id", "plant_id", "status"
    )
    return [PlantBatch(*each) for each in found]


def top_in(batches: Iterable[PlantBatch], batch_id: int) -> int:
    """Walk the parents in memory (F4)."""
    parents = {each.id: each.parent_id for each in batches}
    if batch_id not in parents:
        raise Http404
    while parents[batch_id] is not None:
        batch_id = parents[batch_id]  # type: ignore[assignment]
    return batch_id


def top_id(plant_id: int, batch_id: int) -> int:
    """The top of the batch's line, from one query (F4)."""
    found = Batch.objects.filter(plant_id=plant_id).values_list("id", "parent_batch_id")
    return top_in(
        (PlantBatch(pk, parent, plant_id, "") for pk, parent in found), batch_id
    )


def read_line(by_user: User, batch_id: int) -> Line:
    """The line the batch is in; Http404 when there is no such batch."""
    require(by_user, Permission.VIEW_PLANTS)
    batches = plant_batches_of(batch_id)
    if not batches:
        raise Http404
    top = top_in(batches, batch_id)
    family = read_family(batches[0].plant_id, top)
    ranks = stage_ranks()
    order = tops_down(family)
    reached, _ = subtrees(family, order, ranks)
    effective = Event.objects.effective_events_of(order)
    start = family.intakes.get(top)
    return Line(
        top_id=top,
        batch_ids=tuple(order),
        started_on=None if start is None else day_of(start.occurred_at),
        stages=stages_of(reached[top], ranks),
        days_to_saleable=days_to_saleable(reached[top], ranks, start),
        contaminated=contamination(family, effective),
        is_imported=top in family.imported,
        is_voided=next(b.status for b in batches if b.id == top) == BatchStatus.VOIDED,
        count_differences={
            event: gap
            for events in effective.values()
            for event, gap in count_differences(events).items()
        },
    )


def plant_lines(by_user: User, plant_id: int) -> tuple[LineRow, ...]:
    """Newest line first; none for a voided top or one with no Intake (F12, F13)."""
    require(by_user, Permission.VIEW_PLANTS)
    family, ranks = read_family(plant_id), stage_ranks()
    order = tops_down(family)
    reached, _ = subtrees(family, order, ranks)
    effective = Event.objects.effective_events_of(order)
    lost_by_top = by_line(family, contamination(family, effective))
    by_rank = {rank: code for code, rank in ranks.items()}
    tops = [
        top
        for top in order
        if family.nodes[top].parent_id is None and top in family.intakes
    ]
    tops.sort(key=lambda top: moment(family.intakes[top]), reverse=True)
    return tuple(
        LineRow(
            top_id=top,
            started_on=day_of(family.intakes[top].occurred_at),
            furthest_stage=by_rank[max(r.rank for r in reached[top])]
            if reached[top]
            else "",
            open_batches=sum(
                family.nodes[each].is_open for each in subtree_of(family, top)
            ),
            thrown_away=thrown_away(lost_by_top.get(top, ())),
        )
        for top in tops
    )


def subtree_of(family: Family, top: int) -> list[int]:
    found = [top]
    for each in found:  # grows as it is walked
        found.extend(family.children.get(each, ()))
    return found


def by_line(
    family: Family, rows: Iterable[Contaminated]
) -> dict[int, list[Contaminated]]:
    """The log's rows by the top of the line their batch is in."""
    top_of = {
        each: top
        for top, node in family.nodes.items()
        if node.parent_id is None
        for each in subtree_of(family, top)
    }
    found: dict[int, list[Contaminated]] = {}
    for row in rows:
        found.setdefault(top_of[row.batch_id], []).append(row)
    return found


# ------------------------------------------------------------------ stages


def stages_of(reached: list[Reach], ranks: dict[str, int]) -> tuple[StageReached, ...]:
    """The first arrival at each ranked stage, lowest first. Days are from the
    latest date among the lower ranks; none when a higher stage came first (F2)."""
    code_of = {rank: code for code, rank in ranks.items()}
    first: dict[int, Reach] = {}
    for each in reached:  # oldest first
        first.setdefault(each.rank, each)
    found = []
    for rank in sorted(first):
        arrival = first[rank]
        on = day_of(arrival.at[0])
        before = [day_of(first[lower].at[0]) for lower in first if lower < rank]
        latest = max(before, default=None)
        days = None if latest is None or latest > on else (on - latest).days
        found.append(StageReached(code_of[rank], on, arrival.batch_id, days))
    return tuple(found)


def days_to_saleable(
    reached: list[Reach], ranks: dict[str, int], start: Effective | None
) -> int | None:
    """`growth.lines()`'s rule: the first arrival at saleable or beyond, less the
    first Intake's day; none for a line that starts at saleable (F13)."""
    saleable = saleable_rank(ranks)
    if (
        saleable is None
        or start is None
        or ranks.get(start.stage_to or "", saleable - 1) >= saleable
    ):
        return None
    arrival = next((r for r in reached if r.rank >= saleable), None)
    return (
        None
        if arrival is None
        else (day_of(arrival.at[0]) - day_of(start.occurred_at)).days
    )


# ----------------------------------------------------------- contamination


def contamination(
    family: Family, effective: dict[int, list[Effective]]
) -> tuple[Contaminated, ...]:
    """The log (F10): every Contamination and Quarantine, and the Release and
    Loss rows of a quarantined batch before its first Release; units, dates
    from the events as they count now, reason and note from the event row."""
    by_id = {each.id: each for events in effective.values() for each in events}
    released = first_releases(effective, family)
    kept = Event.objects.filter(batch_id__in=list(family.nodes)).filter(
        Q(action__in=LOG_ACTIONS)
        | Q(action=Action.INTAKE, batch__origin=BatchOrigin.QUARANTINE)
    )
    events = list(kept.select_related("reason").order_by("occurred_at", "id"))
    made_by = {e.operation_id: e.batch_id for e in events if e.action == Action.INTAKE}
    rows = []
    for event in events:
        counted = by_id.get(event.pk)
        if event.action == Action.INTAKE or counted is None:
            continue  # an Intake only names a child; a voided event is not counted
        node = family.nodes[event.batch_id]
        cut = released.get(event.batch_id)
        is_after_release = cut is not None and moment(counted) > cut
        if event.action == Action.LOSS and (
            node.origin != BatchOrigin.QUARANTINE or is_after_release
        ):
            continue
        if event.action == Action.RELEASE and node.origin != BatchOrigin.QUARANTINE:
            continue
        child = (
            made_by.get(event.operation_id)
            if event.action == Action.QUARANTINE
            else None
        )
        rows.append(
            Contaminated(
                event_id=event.pk,
                batch_id=event.batch_id,
                action=event.action,
                child_id=child,
                on=counted.occurred_at.astimezone(BANGKOK),
                qty=0 if event.action == Action.RELEASE else counted.qty_out,
                unit=node.count_unit,
                reason=event.reason.label if event.reason else "",
                note=event.note,
            )
        )
    return tuple(sorted(rows, key=lambda row: (row.on, row.event_id)))


def first_releases(
    effective: dict[int, list[Effective]], family: Family
) -> dict[int, tuple[datetime, int]]:
    """By batch, the moment of its first Release as it counts now."""
    return {
        batch_id: min(moment(each) for each in events if each.action == Action.RELEASE)
        for batch_id, events in effective.items()
        if batch_id in family.nodes
        and any(each.action == Action.RELEASE for each in events)
    }


def thrown_away(rows: Iterable[Contaminated]) -> dict[str, int]:
    """Contamination and the log's losses, by count unit (F11)."""
    return totals_of(rows, THROWN)


def quarantined(rows: Iterable[Contaminated]) -> dict[str, int]:
    """Quarantine rows, by count unit (F11)."""
    return totals_of(rows, (Action.QUARANTINE,))


def totals_of(rows: Iterable[Contaminated], actions: tuple[str, ...]) -> dict[str, int]:
    found: dict[str, int] = {}
    for row in rows:
        if row.action in actions:
            found[row.unit] = found.get(row.unit, 0) + row.qty
    return found
