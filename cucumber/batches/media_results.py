"""Contamination by recipe version (U3.4b design §4.3, §5, AC14–AC18). No writes.

Here, not in `media`, so `media` imports no events or batches (F15, Q6).

A batch is counted once, against the version in use on the Bangkok date of its
medium entry (F3, Q5). Its split children add to it; quarantine batches don't
(F4). Contamination = units thrown away + units quarantined, out of the units
put on (F5), a net increase found by stock counts included (G4). Counted per
reported unit (D-22, U5.8a); a figure shows from `MIN_BATCHES`.

The two pages are at the end: they pick and word what the counting found.
"""

import re
from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from urllib.parse import urlencode

from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from cucumber.accounts.permissions import Permission, allowed_for
from cucumber.batches.in_plants import batch_basis
from cucumber.batches.models import Batch, BatchOrigin, BatchStatus
from cucumber.core.dates import BANGKOK, day_words
from cucumber.events.models import Action
from cucumber.events.projection import Effective
from cucumber.events.totals import BatchTotals, batch_totals
from cucumber.ids.formats import batch_short_name
from cucumber.media.models import MediaRecipeVersion
from cucumber.media.reading import version_in_use, versions_of
from cucumber.media.views import medium_or_404
from cucumber.references.fixed import CountUnit
from cucumber.references.lists import ListName
from cucumber.references.reading import all_items

MIN_BATCHES = 5  # AC15, spec Q8
SPLIT_DEPTH_MAX = 10  # split chains followed this far down (review)
CONTAMINATED = (Action.CONTAMINATION, Action.QUARANTINE)
BEFORE_VERSION_1 = "none"  # `v=` for batches put on before any version
VERSION_PARAM = re.compile(r"\d{1,6}", re.ASCII)


@dataclass(frozen=True)
class BatchCounted:
    """One medium-root batch (F3, F4). `count_unit` is the unit its figure is
    in and `put_on`, `contaminated` are in it (U5.8a F4), not the stored one."""

    batch_id: int
    shown_id: str
    entered_on: date
    stage: str | None
    count_unit: str
    put_on: int
    contaminated: int
    is_open: bool  # the root, or a split child it adds up, is open (F6)
    version_no: int | None  # None: before version 1 (F7)
    is_estimate: bool = False  # a plants-per-vessel number was used (U5.8a F5)


@dataclass(frozen=True)
class Figure:
    """One cell of the results table."""

    version_no: int | None
    count_unit: str
    batches: int
    still_open: int
    put_on: int
    contaminated: int
    percent: Decimal | None  # None below MIN_BATCHES (AC15)
    is_estimate: bool = False  # any batch behind it is (U5.8a F5)


@dataclass(frozen=True)
class Part:
    """A batch's status and event totals: a root, or a split child of one."""

    status: str
    totals: BatchTotals


def batches_counted(media_code: str, stage: str | None) -> tuple[BatchCounted, ...]:
    """Every medium-root batch of `media_code`, oldest entry first; `stage`
    keeps only those put on at that stage (F8).

    Three queries, two more for each level of splits, and one that finds no
    deeper level.
    """
    versions = tuple(
        MediaRecipeVersion.objects.filter(media_code_id=media_code).values_list(
            "version_no", "in_use_from"
        )
    )
    # Any event row naming the code, an original or a correction (F9).
    counted = medium_roots(
        batches_with(events__media_code=media_code),
        lambda entry: entry.media_code == media_code,
        {media_code: versions},
    )
    return tuple(each for each in counted if stage is None or each.stage == stage)


def batches_with(**event_row: object) -> dict[int, Batch]:
    """By id, with their plants: the batches with one event row matching all of
    `event_row`. Quarantine batches are counted on the parent (F4)."""
    found = (
        Batch.objects.filter(**event_row)
        .exclude(origin=BatchOrigin.QUARANTINE)
        .select_related("plant")
        .distinct()
    )
    return {batch.pk: batch for batch in found}


def medium_roots(
    candidates: dict[int, Batch],
    wanted: Callable[[Effective], bool],
    versions: Mapping[str, tuple[tuple[int, date], ...]],
) -> tuple[BatchCounted, ...]:
    """The candidates whose medium entry is `wanted`, counted, oldest first
    (U5.1a design F1); `versions` by media code."""
    totals = batch_totals(candidates.keys(), CONTAMINATED)
    roots: dict[int, Effective] = {  # batch id -> its medium entry
        batch_id: found.entry
        for batch_id, found in totals.items()
        if found.entry is not None and wanted(found.entry)
    }
    splits = split_children(roots.keys())
    return tuple(
        count_batch(
            candidates[batch_id],
            entry,
            (
                Part(candidates[batch_id].status, totals[batch_id]),
                *splits.get(batch_id, []),
            ),
            versions.get(entry.media_code or "", ()),
        )
        for batch_id, entry in sorted(
            roots.items(), key=lambda root: (root[1].occurred_at, root[0])
        )
    )


def percent(contaminated: int, put_on: int, batches: int) -> Decimal | None:
    """None below `MIN_BATCHES` or with nothing put on (U5.1a AC6)."""
    if batches < MIN_BATCHES or not put_on:
        return None
    exact = Decimal(contaminated) * 100 / put_on
    return exact.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


def split_children(root_ids: Collection[int]) -> dict[int, list[Part]]:
    """By root, the split descendants with no medium of their own, a level at a
    time; a child with its own medium is a root of that one."""
    found: defaultdict[int, list[Part]] = defaultdict(list)
    root_of = {batch_id: batch_id for batch_id in root_ids}  # this level's parents
    for _level in range(SPLIT_DEPTH_MAX):
        if not root_of:
            break
        children = list(
            Batch.objects.filter(
                parent_batch_id__in=root_of.keys(), origin=BatchOrigin.SPLIT
            ).values_list("id", "parent_batch_id", "status")
        )
        totals = batch_totals([child[0] for child in children], CONTAMINATED)
        below: dict[int, int] = {}
        for child_id, parent_id, status in children:
            own = totals.get(child_id, BatchTotals())
            if own.entry is None:
                below[child_id] = root_of[parent_id]
                found[root_of[parent_id]].append(Part(status, own))
        root_of = below
    return found


def count_batch(
    batch: Batch,
    entry: Effective,
    parts: tuple[Part, ...],
    versions: tuple[tuple[int, date], ...],
) -> BatchCounted:
    """Units put on are the entry's, plus each Transfer into a part (a split
    child's own units were put on with the root), plus what the parts' counts
    found in all, if that is more: a miscount put right cancels out, and the
    contaminated units can't outnumber those put on."""
    transferred_in = sum(part.totals.transferred_in for part in parts)
    if entry.action == Action.TRANSFER:
        transferred_in -= entry.qty_in
    counted_up = sum(part.totals.counted_up for part in parts)
    entered_on = entry.occurred_at.astimezone(BANGKOK).date()
    figure = batch_basis(batch)
    return BatchCounted(
        batch_id=batch.pk,
        shown_id=batch_short_name(batch.plant.sku_id, batch.plant_id, batch.plant_seq),
        entered_on=entered_on,
        stage=entry.stage_to,
        count_unit=figure.unit,
        put_on=figure.of(entry.qty_in + transferred_in + max(counted_up, 0)),
        contaminated=figure.of(sum(part.totals.units_out for part in parts)),
        is_open=any(part.status == BatchStatus.OPEN for part in parts),
        version_no=version_in_use(versions, entered_on),
        is_estimate=figure.is_estimate,
    )


def figures(counted: Iterable[BatchCounted]) -> tuple[Figure, ...]:
    """One figure per version and count unit: newest version first, "before
    version 1" last, count units by key. Pure."""
    cells: defaultdict[tuple[int | None, str], list[BatchCounted]] = defaultdict(list)
    for each in counted:
        cells[each.version_no, each.count_unit].append(each)
    order = sorted(cells, key=lambda key: (key[0] is None, -(key[0] or 0), key[1]))
    return tuple(figure(*key, cells[key]) for key in order)


def figure(
    version_no: int | None, count_unit: str, batches: list[BatchCounted]
) -> Figure:
    put_on = sum(each.put_on for each in batches)
    contaminated = sum(each.contaminated for each in batches)
    return Figure(
        version_no=version_no,
        count_unit=count_unit,
        batches=len(batches),
        still_open=sum(each.is_open for each in batches),
        put_on=put_on,
        contaminated=contaminated,
        percent=percent(contaminated, put_on, len(batches)),
        is_estimate=any(each.is_estimate for each in batches),
    )


# ------------------------------------------------------------ the pages


@dataclass(frozen=True)
class FigureShown:
    unit: str
    value: str  # "5.0 % (3 of 60)", or "Not enough batches yet (3 of 5)"
    behind: str  # "5 batches, 2 still open"
    href: str  # the batches behind it (AC17)


def not_enough(batches: int) -> str:
    return _("Not enough batches yet (%(n)d of %(min)d)") % {
        "n": batches,
        "min": MIN_BATCHES,
    }


def rate_words(
    rate: Decimal | None,
    contaminated: int,
    put_on: int,
    batches: int,
    is_about: bool = False,
) -> str:
    """`3.1 % (4 of 128)`; an estimate `3.1 % (4 of about 128)` (U5.8a F5)."""
    if rate is None:
        return not_enough(batches)
    if is_about:
        words = _("%(percent)s %% (%(contaminated)d of about %(put_on)d)")
    else:
        words = _("%(percent)s %% (%(contaminated)d of %(put_on)d)")
    return words % {
        "percent": rate,
        "contaminated": contaminated,
        "put_on": put_on,
    }


def behind_words(batches: int, still_open: int) -> str:
    return ngettext(
        "%(n)d batch, %(open)d still open",
        "%(n)d batches, %(open)d still open",
        batches,
    ) % {"n": batches, "open": still_open}


def figure_shown(found: Figure, code: str, stage: str) -> FigureShown:
    query = {
        "v": BEFORE_VERSION_1 if found.version_no is None else found.version_no,
        "unit": found.count_unit,
    } | ({"stage": stage} if stage else {})
    return FigureShown(
        unit=CountUnit(found.count_unit).label,
        value=rate_words(
            found.percent,
            found.contaminated,
            found.put_on,
            found.batches,
            found.is_estimate,
        ),
        behind=behind_words(found.batches, found.still_open),
        href=f"{reverse('medium_results_batches', args=[code])}?{urlencode(query)}",
    )


def version_titles(code: str) -> dict[int | None, str]:
    """Each version's heading by number, and the one for before version 1."""
    listed = versions_of(code)  # newest first
    titles: dict[int | None, str] = {
        None: _("Before version 1 (no recipe yet)"),
    }
    for each in listed:
        current = each.version_no == listed[0].version_no
        name = _("Version %(n)d (current)") if current else _("Version %(n)d")
        titles[each.version_no] = _("%(version)s · in use from %(date)s") % {
            "version": name % {"n": each.version_no},
            "date": day_words(each.in_use_from),
        }
    return titles


def chosen_stage(request: HttpRequest, counted: tuple[BatchCounted, ...]) -> str:
    """`?stage=`: "" for all, or a stage that occurs; anything else is a 404."""
    stage = request.GET.get("stage", "")
    if stage and stage not in {each.stage for each in counted}:
        raise Http404
    return stage


@allowed_for(Permission.VIEW_MEDIA)
@never_cache
@require_safe
def medium_results(request: HttpRequest, code: str) -> HttpResponse:
    """`/media/<code>/results/?stage=`: contamination by version (AC14, AC15)."""
    medium = medium_or_404(code)
    counted = batches_counted(code, None)
    stage = chosen_stage(request, counted)
    shown = figures(each for each in counted if not stage or each.stage == stage)
    titles = version_titles(code)
    # Every version, newest first, with or without batches (G4); then "before
    # version 1", only if it has some.
    lines: dict[int | None, list[FigureShown]] = {
        number: [] for number in titles if number is not None
    }
    for found in shown:
        lines.setdefault(found.version_no, []).append(figure_shown(found, code, stage))
    occurring = {each.stage for each in counted}
    return render(
        request,
        "batches/media_results.html",
        {
            "medium": medium,
            "stage": stage,
            "stages": tuple(
                item
                for item in all_items(ListName.STAGES).values()
                if item.code in occurring
            ),
            "groups": [(titles[number], found) for number, found in lines.items()],
            "no_batches": not_enough(0),
            "min_batches": MIN_BATCHES,
        },
    )


@allowed_for(Permission.VIEW_MEDIA)
@never_cache
@require_safe
def medium_results_batches(request: HttpRequest, code: str) -> HttpResponse:
    """`…/results/batches/?v=&unit=&stage=`: the batches behind one figure
    (AC17). `unit` and `stage` must occur in the data; a bad value is a 404."""
    medium = medium_or_404(code)
    counted = batches_counted(code, None)
    stage = chosen_stage(request, counted)
    version = request.GET.get("v", "")
    if version != BEFORE_VERSION_1 and not VERSION_PARAM.fullmatch(version):
        raise Http404
    version_no = None if version == BEFORE_VERSION_1 else int(version)
    unit = request.GET.get("unit", "")
    behind = tuple(
        each
        for each in counted
        if (each.version_no, each.count_unit) == (version_no, unit)
        and (not stage or each.stage == stage)
    )
    if not behind:
        raise Http404
    [total] = figures(behind)
    results = reverse("medium_results", args=[code])
    return render(
        request,
        "batches/media_results_batches.html",
        {
            "medium": medium,
            "title": version_titles(code)[version_no],
            "stage": stage,
            "figure": figure_shown(total, code, stage),
            "total": total,
            "batches": tuple(
                (
                    each,
                    day_words(each.entered_on),
                    reverse("batch", args=[each.batch_id]),
                )
                for each in behind
            ),
            "results_href": f"{results}?{urlencode({'stage': stage})}"
            if stage
            else results,
        },
    )
