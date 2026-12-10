"""The Dashboard's bars and words (U5.3 design §5, §15). Presentation only: the
figures are `dashboard.board`'s, the wording the Metrics tables' own.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from urllib.parse import urlencode

from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from cucumber.batches.dashboard import Board, NowCell
from cucumber.batches.growth import FactorCell, Growth, StageCell
from cucumber.batches.growth_views import EMPTY, days_words, factor_words
from cucumber.batches.media_results import rate_words
from cucumber.batches.metrics import By, Cell
from cucumber.core.kit import item_text
from cucumber.references.fixed import CountUnit, count_words
from cucumber.references.lists import ListName
from cucumber.references.reading import all_items


@dataclass(frozen=True)
class Bar:
    value: str  # always written (AC8)
    href: str = ""
    share: int | None = None  # 0–100 of the block's largest; None draws no bar
    who: str = ""  # "Team" or "You" with "Just me"


@dataclass(frozen=True)
class Line:
    label: str
    bars: tuple[Bar, ...]


@dataclass(frozen=True)
class Block:
    lines: tuple[Line, ...]
    heading: str = ""  # the count unit: one scale each (AC4)
    group: str = ""  # "Quarantined", before its first block


@dataclass(frozen=True)
class Chart:
    anchor: str
    title: str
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


def share(value: int | Decimal | None, largest: int | Decimal) -> int | None:
    if value is None:
        return None
    return round(100 * value / largest) if largest else 0


def stage_name() -> Callable[[str], str]:
    stages = all_items(ListName.STAGES)

    def name(code: str) -> str:
        return item_text(ListName.STAGES, stages, code) if code else _("No stage")

    return name


def now_chart(found: Sequence[NowCell], plant: str) -> Chart:
    name = stage_name()
    blocks = []
    grouped_by = dict.fromkeys((c.is_quarantined, c.count_unit) for c in found)
    held_before = False
    for held, unit in sorted(grouped_by):
        inside = [c for c in found if (c.is_quarantined, c.count_unit) == (held, unit)]
        largest = max(c.units for c in inside)
        lines = []
        for c in inside:
            query = {
                "stage": c.stage,
                "unit": unit,
                "quarantined": int(held),
                "plant": plant,
            }
            bar = Bar(
                count_words(unit, c.units),
                f"{reverse('metrics_now')}?{urlencode(query)}",
                share(c.units, largest),
            )
            lines.append(Line(name(c.stage), (bar,)))
        group = _("Quarantined") if held and not held_before else ""
        held_before = held_before or held
        blocks.append(Block(tuple(lines), unit_heading(unit), group))
    return Chart(
        "chart-now", _("Units in each stage now"), tuple(blocks), _("No open batches.")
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


def figure(by: By, cell: Cell) -> tuple[Decimal | int | None, str]:
    """A cell's number and its words, as its table shows them."""
    if by is By.OUTPUT:
        return cell.made, _("%(made)d made") % {"made": cell.made}
    words = rate_words(cell.percent, cell.contaminated, cell.put_on, cell.batches)
    return cell.percent, words


def cell_bar(
    by: By, cell: Cell, largest: Decimal | int, asked: Asked, who: str, is_you: bool
) -> Bar:
    number, words = figure(by, cell)
    href = list_href(by.value, cell.key, cell.count_unit, asked, is_you)
    return Bar(words, href, share(number, largest), who)


def cell_blocks(
    by: By,
    team: Sequence[Cell],
    mine: Sequence[Cell] | None,
    label: Callable[[str], str],
    asked: Asked,
) -> tuple[Block, ...]:
    """Charts 2–4: one block per count unit; with "Just me", You under Team."""
    yours = {(c.key, c.count_unit): c for c in mine or ()}
    blocks = []
    for unit in sorted({c.count_unit for c in team}):
        inside = [c for c in team if c.count_unit == unit]
        both = [*inside, *(c for c in yours.values() if c.count_unit == unit)]
        numbers = [figure(by, c)[0] for c in both]
        largest = max((n for n in numbers if n is not None), default=0)
        lines = []
        for c in inside:
            who = "" if mine is None else _("Team")
            bars = [cell_bar(by, c, largest, asked, who, False)]
            if mine is not None:
                own = yours.get((c.key, unit))
                bars.append(
                    Bar(_("You: none"))
                    if own is None
                    else cell_bar(by, own, largest, asked, _("You"), True)
                )
            lines.append(Line(label(c.key), tuple(bars)))
        blocks.append(Block(tuple(lines), unit_heading(unit)))
    return tuple(blocks)


def three_charts(board: Board, asked: Asked) -> tuple[Chart, ...]:
    media = all_items(ListName.MEDIA_CODES)

    def medium(code: str) -> str:
        return item_text(ListName.MEDIA_CODES, media, code)

    drawn = (
        ("chart-weeks", _("Contamination % by week"), By.WEEK,
         board.weeks, board.my_weeks, str,
         _("No batches put on between these dates.")),
        ("chart-output", _("Units made by week"), By.OUTPUT,
         board.output, board.my_output, str,
         _("Nothing was made by subculture between these dates.")),
        ("chart-media", _("Contamination % by medium"), By.MEDIUM,
         board.media, board.my_media, medium,
         _("No batches put on between these dates.")),
    )  # fmt: skip
    return tuple(
        Chart(
            anchor,
            title,
            cell_blocks(by, team, mine, label, asked),
            empty,
            table_href(by.value, asked.dates),
        )
        for anchor, title, by, team, mine, label, empty in drawn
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
        largest = max((c.factor for c in inside if c.factor is not None), default=0)
        lines = tuple(
            Line(
                plants.get(c.key, c.key),
                (
                    Bar(
                        factor_words(c),
                        list_href(Growth.FACTOR.value, c.key, unit, asked),
                        share(c.factor, largest),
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
        tuple(blocks),
        str(EMPTY[Growth.FACTOR]),
        table_href(Growth.FACTOR.value, asked.dates),
        more=more % {"n": left_out} if left_out else "",
    )


def stage_chart(found: Sequence[StageCell], asked: Asked) -> Chart:
    name = stage_name()
    largest = max(
        (c.median_days for c in found if c.median_days is not None), default=0
    )
    lines = tuple(
        Line(
            name(c.key),
            (
                Bar(
                    days_words(c),
                    list_href(Growth.STAGE.value, c.key, "", asked),
                    share(c.median_days, largest),
                ),
            ),
        )
        for c in found
    )
    first, last = asked.stage_dates["from"], asked.stage_dates["to"]
    return Chart(
        "chart-stages",
        _("Median days in each stage"),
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
