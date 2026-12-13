"""The Dashboard's six charts (U5.3 design §4.3). Reads only.

Charts 2–6 are the Metrics tables' own cells (AC3): nothing here works out a
rate, a factor or a median. Chart 1, units in each stage now, is its own read.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from django.contrib.auth.models import User
from django.db.models import Count, QuerySet, Sum
from django.http import Http404

from cucumber.accounts.permissions import Permission, require
from cucumber.batches.growth import (
    FactorCell,
    StageCell,
    factor_cells,
    factors,
    read_family,
    stage_cells,
    stage_ranks,
    stays,
)
from cucumber.batches.in_plants import basis, reported_as
from cucumber.batches.metrics import (
    By,
    Cell,
    MetricBatch,
    Period,
    Scope,
    cells,
    counted_in,
    made_some,
    mine_of,
    scoped,
)
from cucumber.batches.models import Batch, BatchStatus


@dataclass(frozen=True)
class NowCell:
    """One bar of chart 1: the open batches at one stage, in one reported unit
    (U5.8a F8); `units` is the plants figure for "plant"."""

    stage: str  # "" = no stage
    count_unit: str
    is_quarantined: bool
    batches: int
    units: int
    is_estimate: bool = False  # a plants-per-vessel number was used


@dataclass(frozen=True)
class Board:
    now: tuple[NowCell, ...]  # chart 1
    weeks: tuple[Cell, ...]  # chart 2
    output: tuple[Cell, ...]  # chart 3
    media: tuple[Cell, ...]  # chart 4
    factors: tuple[FactorCell, ...]  # chart 5
    stages: tuple[StageCell, ...]  # chart 6
    my_weeks: tuple[Cell, ...] | None  # None unless "Just me"
    my_output: tuple[Cell, ...] | None
    my_media: tuple[Cell, ...] | None


def open_stock(plant_pk: int | None) -> QuerySet[Batch]:
    """What chart 1 and the list behind a bar both read, so they agree."""
    found = Batch.objects.filter(status=BatchStatus.OPEN, live_count__gt=0)
    return found if plant_pk is None else found.filter(plant_id=plant_pk)


def stage_now(by_user: User, plant_pk: int | None) -> tuple[NowCell, ...]:
    """Open batches with units left, by stage and reported unit (AC2, F9;
    U5.8a F8): one query, folded through `basis`."""
    require(by_user, Permission.VIEW_DASHBOARDS)
    rows = (
        open_stock(plant_pk)
        .values("stage_id", "count_unit", "plants_per_vessel", "quarantined")
        .annotate(batches=Count("id"), units=Sum("live_count"))
        .order_by()
    )
    ranks = stage_ranks()

    def place(cell: NowCell) -> tuple[bool, bool, bool, int, str, str]:
        return (
            cell.is_quarantined,
            cell.stage == "",
            cell.stage not in ranks,
            ranks.get(cell.stage, 0),
            cell.stage,
            cell.count_unit,
        )

    return tuple(sorted(folded(rows), key=place))


def folded(rows: Iterable[Mapping[str, Any]]) -> list[NowCell]:
    """One cell per (stage, reported unit, quarantined)."""
    cells: dict[tuple[str, str, bool], NowCell] = {}
    for row in rows:
        figure = basis(row["count_unit"], row["stage_id"], row["plants_per_vessel"])
        key = (row["stage_id"] or "", figure.unit, row["quarantined"])
        had = cells.get(key, NowCell(*key, 0, 0))
        cells[key] = NowCell(
            *key,
            had.batches + row["batches"],
            had.units + figure.of(row["units"]),
            had.is_estimate or figure.is_estimate,
        )
    return list(cells.values())


def now_behind(
    by_user: User,
    plant_pk: int | None,
    stage: str,
    unit: str,
    is_quarantined: bool,
) -> tuple[Batch, ...]:
    """The open batches behind one chart 1 bar; none is a 404."""
    require(by_user, Permission.VIEW_DASHBOARDS)
    found = tuple(
        open_stock(plant_pk)
        .filter(reported_as(unit), stage_id=stage or None, quarantined=is_quarantined)
        .select_related("plant")
        .order_by("plant_id", "plant_seq")
    )
    if not found:
        raise Http404
    return found


def three_charts(
    found: tuple[MetricBatch, ...],
) -> tuple[tuple[Cell, ...], tuple[Cell, ...], tuple[Cell, ...]]:
    """Charts 2, 3 and 4 over one set of batches."""
    return (
        cells(found, By.WEEK),
        cells(made_some(found), By.OUTPUT),
        cells(found, By.MEDIUM),
    )


def board(
    by_user: User, period: Period, scope: Scope, stages_period: Period | None = None
) -> Board:
    """All six charts. Chart 6 reads `stages_period` when given (F17)."""
    if scope.is_mine:
        mine_of(by_user)  # refused before anything is read (F6)
    else:
        require(by_user, Permission.VIEW_DASHBOARDS)
    plant = scope.plant_pk
    team = scoped(by_user, counted_in(period), Scope(plant))
    weeks, output, media = three_charts(team)
    mine = three_charts(scoped(by_user, team, scope)) if scope.is_mine else None
    family = read_family()
    sessions = factors(by_user, period, family)
    stayed = stays(by_user, stages_period or period, family)
    return Board(
        now=stage_now(by_user, plant),
        weeks=weeks,
        output=output,
        media=media,
        factors=factor_cells(s for s in sessions if plant in (None, s.plant_pk)),
        stages=stage_cells(s for s in stayed if plant in (None, s.plant_pk)),
        my_weeks=mine[0] if mine else None,
        my_output=mine[1] if mine else None,
        my_media=mine[2] if mine else None,
    )
