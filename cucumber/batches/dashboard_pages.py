"""The Dashboard's rows and words (U5.3 design §5, §15). Presentation only: the
figures are `dashboard.board`'s, the wording the Metrics tables' own.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from urllib.parse import urlencode

from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from cucumber.batches.dashboard import Board, NowCell
from cucumber.batches.growth import FactorCell, Growth, StageCell
from cucumber.batches.growth_views import EMPTY, days_words, factor_words
from cucumber.batches.media_results import rate_words
from cucumber.batches.metrics import By, Cell
from cucumber.core.dates import week_key_words
from cucumber.core.kit import item_text
from cucumber.references.fixed import CountUnit, count_words
from cucumber.references.lists import ListName
from cucumber.references.reading import all_items


@dataclass(frozen=True)
class Bar:
    value: str  # always written (AC8)
    href: str = ""


@dataclass(frozen=True)
class Line:
    label: str
    bars: tuple[Bar, ...]


@dataclass(frozen=True)
class Block:
    lines: tuple[Line, ...]
    heading: str = ""  # the count unit, never added together (AC4)
    group: str = ""  # "Quarantined"


@dataclass(frozen=True)
class Chart:
    anchor: str
    title: str
    columns: tuple[str, ...]  # the label's heading, then one per bar
    blocks: tuple[Block, ...]
    empty: str
    table_href: str = ""
    note: str = ""  # the dates, where they differ from the form's
    more: str = ""  # chart 5's plants with no factor


@dataclass(frozen=True)
class Asked:
    """What the links carry on: the filters the charts were drawn with."""

    dates: Mapping[str, str]
    stage_dates: Mapping[str, str]  # chart 6's (F17)
    plant: str
    is_mine: bool


def unit_heading(unit: str) -> str:
    match unit:
        case CountUnit.PLANT:
            return _("In plants")
        case CountUnit.VESSEL:
            return _("In vessels")
        case CountUnit.SEED:
            return _("In seeds")
        case _:
            return _("In mg")


def stage_name() -> Callable[[str], str]:
    stages = all_items(ListName.STAGES)

    def name(code: str) -> str:
        return item_text(ListName.STAGES, stages, code) if code else _("No stage")

    return name


def now_chart(found: Sequence[NowCell], plant: str) -> Chart:
    """One table, each row in its own unit (AC4); quarantined stock apart."""
    name = stage_name()
    lines: dict[bool, list[Line]] = {}
    for c in found:  # already in order, quarantined last
        query = {
            "stage": c.stage,
            "unit": c.count_unit,
            "quarantined": int(c.is_quarantined),
            "plant": plant,
        }
        bar = Bar(
            count_words(c.count_unit, c.units),
            f"{reverse('metrics_now')}?{urlencode(query)}",
        )
        lines.setdefault(c.is_quarantined, []).append(Line(name(c.stage), (bar,)))
    blocks = tuple(
        Block(tuple(inside), group=_("Quarantined") if held else "")
        for held, inside in lines.items()
    )
    return Chart(
        "chart-now",
        _("Units in each stage now"),
        (_("Stage"), _("Units")),
        blocks,
        _("No open batches."),
    )


def list_href(by: str, key: str, unit: str, asked: Asked, is_you: bool = False) -> str:
    """The batches behind a bar; only a You bar carries `me` (F13). Others
    carry `back_me` with "Just me" on, so Back can switch it on again."""
    dates = asked.stage_dates if by == Growth.STAGE else asked.dates
    query = {
        "by": by,
        "key": key,
        "unit": unit,
        **dates,
        "plant": asked.plant,
        "back": "dashboard",
    }
    if is_you:
        query["me"] = "1"
    elif asked.is_mine:
        query["back_me"] = "1"
    return f"{reverse('metrics_batches')}?{urlencode(query)}"


def table_href(by: str, dates: Mapping[str, str]) -> str:
    return f"{reverse('metrics')}?{urlencode({'by': by, **dates})}"


def figure(by: By, cell: Cell) -> str:
    """A cell's words, as its table shows them."""
    if by is By.OUTPUT:
        return _("%(made)d made") % {"made": cell.made}
    return rate_words(cell.percent, cell.contaminated, cell.put_on, cell.batches)


def cell_bar(by: By, cell: Cell, asked: Asked, is_you: bool) -> Bar:
    href = list_href(by.value, cell.key, cell.count_unit, asked, is_you)
    return Bar(figure(by, cell), href)


def cell_blocks(
    by: By,
    team: Sequence[Cell],
    mine: Sequence[Cell] | None,
    label: Callable[[str], str],
    asked: Asked,
) -> tuple[Block, ...]:
    """Charts 2–4: one block per count unit; with "Just me", You beside Team."""
    yours = {(c.key, c.count_unit): c for c in mine or ()}
    blocks = []
    for unit in sorted({c.count_unit for c in team}):
        inside = [c for c in team if c.count_unit == unit]
        lines = []
        for c in inside:
            bars = [cell_bar(by, c, asked, False)]
            if mine is not None:
                own = yours.get((c.key, unit))
                bars.append(
                    Bar(_("You: none"))
                    if own is None
                    else cell_bar(by, own, asked, True)
                )
            lines.append(Line(label(c.key), tuple(bars)))
        blocks.append(Block(tuple(lines), unit_heading(unit)))
    return tuple(blocks)


def three_charts(board: Board, asked: Asked) -> tuple[Chart, ...]:
    media = all_items(ListName.MEDIA_CODES)

    def medium(code: str) -> str:
        return item_text(ListName.MEDIA_CODES, media, code)

    drawn = (
        ("chart-weeks", _("Contamination % by week"),
         (_("Week"), _("Contamination")), By.WEEK,
         board.weeks, board.my_weeks, week_key_words,
         _("No batches put on between these dates.")),
        ("chart-output", _("Units made by week"),
         (_("Week"), _("Made")), By.OUTPUT,
         board.output, board.my_output, week_key_words,
         _("Nothing was made by subculture between these dates.")),
        ("chart-media", _("Contamination % by medium"),
         (_("Medium"), _("Contamination")), By.MEDIUM,
         board.media, board.my_media, medium,
         _("No batches put on between these dates.")),
    )  # fmt: skip
    return tuple(
        Chart(
            anchor,
            title,
            columns if mine is None else (columns[0], _("Team"), _("You")),
            cell_blocks(by, team, mine, label, asked),
            empty,
            table_href(by.value, asked.dates),
        )
        for anchor, title, columns, by, team, mine, label, empty in drawn
    )


def factor_chart(
    found: Sequence[FactorCell], plants: Mapping[str, str], asked: Asked
) -> Chart:
    """The plants with a factor, then how many have none (Q3); a chosen plant
    always shows its line."""
    with_factor = {c.key for c in found if c.factor is not None}
    shown = [c for c in found if asked.plant or c.key in with_factor]
    left_out = len({c.key for c in found} - {c.key for c in shown})
    blocks = []
    for unit in sorted({c.count_unit for c in shown}):
        inside = [c for c in shown if c.count_unit == unit]
        lines = tuple(
            Line(
                plants.get(c.key, c.key),
                (
                    Bar(
                        factor_words(c),
                        list_href(Growth.FACTOR.value, c.key, unit, asked),
                    ),
                ),
            )
            for c in inside
        )
        blocks.append(Block(lines, unit_heading(unit)))
    more = ngettext(
        "%(n)d more plant: not enough sessions yet",
        "%(n)d more plants: not enough sessions yet",
        left_out,
    )
    return Chart(
        "chart-factors",
        _("Multiplication factor by plant"),
        (_("Plant"), _("Factor")),
        tuple(blocks),
        str(EMPTY[Growth.FACTOR]),
        table_href(Growth.FACTOR.value, asked.dates),
        more=more % {"n": left_out} if left_out else "",
    )


def stage_chart(found: Sequence[StageCell], asked: Asked) -> Chart:
    name = stage_name()
    lines = tuple(
        Line(
            name(c.key),
            (
                Bar(
                    days_words(c),
                    list_href(Growth.STAGE.value, c.key, "", asked),
                ),
            ),
        )
        for c in found
    )
    first, last = asked.stage_dates["from"], asked.stage_dates["to"]
    return Chart(
        "chart-stages",
        _("Median days in each stage"),
        (_("Stage"), _("Days")),
        (Block(lines),) if lines else (),
        str(EMPTY[Growth.STAGE]),
        table_href(Growth.STAGE.value, asked.stage_dates),
        note=_("The dates chosen above") if first or last else _("All dates"),
    )


def charts(board: Board, plants: Mapping[str, str], asked: Asked) -> tuple[Chart, ...]:
    """All six, in AC1's order."""
    return (
        now_chart(board.now, asked.plant),
        *three_charts(board, asked),
        factor_chart(board.factors, plants, asked),
        stage_chart(board.stages, asked),
    )
