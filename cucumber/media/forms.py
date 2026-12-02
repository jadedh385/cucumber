"""Reading the recipe edit page's post (U3.4a design §5.2, F9). No rules here.

The page posts `row_<i>_component`, `row_<i>_amount`, `row_<i>_unit` for the
rows it shows, and `shown`, how many it showed. Only the first `READ_ROWS`
posted rows are read, so a crafted post can't make the server work harder; a
blank row is kept as typed (the service ignores it), and `button` says what
the person pressed. The service checks and saves; this module only reads.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal

from cucumber.media.reading import Version
from cucumber.media.services import RECIPE_MAX_LINES, Line, Recipe

SPARE_ROWS = 3  # blank rows under the filled ones, and what "Add 3 more rows" adds
ROW_CAP = RECIPE_MAX_LINES
READ_ROWS = ROW_CAP + SPARE_ROWS
MORE_ROWS = "more_rows"
SAVE = "save"
ADD_COMPONENT = "add_component"
ADD_UNIT = "add_unit"

# Which field a refusal is shown under; any other refusal is shown on top.
REFUSAL_FIELDS = {
    "recipe_reason_missing": "reason",
    "recipe_reason_too_long": "reason",
    "recipe_base_too_long": "base_medium",
    "recipe_note_too_long": "note",
    "recipe_ph_invalid": "target_ph",
    "recipe_in_use_invalid": "in_use_from",
    "recipe_in_use_too_early": "in_use_from",
    "recipe_in_use_future": "in_use_from",
    "media_recipe_versions_in_use_window": "in_use_from",
    "media_recipe_versions_in_use_order": "in_use_from",
}


@dataclass(frozen=True)
class Posted:
    """The edit page as posted: what was typed, and which button was pressed."""

    base_medium: str
    target_ph: str
    note: str
    reason: str
    based_on: str
    rows: tuple[Line, ...]  # the rows as typed, blanks included, up to `shown`
    shown: int  # how many rows the page shows
    button: str
    new_component: str
    new_unit: str
    in_use_from: str = ""  # U3.4b AC19, as posted; "" is today

    def recipe(self) -> Recipe:
        """What the service saves: the rows with anything in them."""
        filled = tuple(row for row in self.rows if is_filled(row))
        return Recipe(self.base_medium, self.target_ph, self.note, filled)

    def row_number(self, index: int) -> int:
        """The number the page shows for the recipe's row `index`: the blank
        rows left out of the recipe are counted here."""
        filled = [at for at, row in enumerate(self.rows) if is_filled(row)]
        return filled[index] + 1


def read(post: Mapping[str, str]) -> Posted:
    """The page's post, as typed; a missing field is blank."""
    rows = tuple(row_at(post, index) for index in range(READ_ROWS))
    button = post.get("button", "")
    shown = shown_rows(post, rows, button)
    return Posted(
        base_medium=post.get("base_medium", ""),
        target_ph=post.get("target_ph", "").strip(),
        note=post.get("note", ""),
        reason=post.get("reason", ""),
        based_on=post.get("based_on", ""),  # as posted: the service reads it
        rows=rows[:shown],
        shown=shown,
        button=button,
        new_component=post.get("new_component", ""),
        new_unit=post.get("new_unit", ""),
        in_use_from=changed_date(post),
    )


def changed_date(post: Mapping[str, str]) -> str:
    """The in-use date, or "" (today) when it is still the page's own default:
    a page left open overnight must not save yesterday."""
    typed = post.get("in_use_from", "").strip()
    return "" if typed == post.get("in_use_default", "") else typed


def is_filled(row: Line) -> bool:
    """A row with anything typed in it; a blank row is ignored."""
    return bool(row.component or row.amount or row.unit)


def row_at(post: Mapping[str, str], index: int) -> Line:
    return Line(
        component=post.get(f"row_{index}_component", "").strip(),
        amount=post.get(f"row_{index}_amount", "").strip(),
        unit=post.get(f"row_{index}_unit", "").strip(),
    )


def shown_rows(post: Mapping[str, str], rows: tuple[Line, ...], button: str) -> int:
    """The rows to show: the filled ones and the spares, or what the page showed,
    plus three when "Add 3 more rows" was pressed; never past the cap."""
    filled_to = max(
        (index + 1 for index, row in enumerate(rows) if is_filled(row)), default=0
    )
    typed = posted_count(post.get("shown", ""), filled_to + SPARE_ROWS)
    shown = max(typed, filled_to)
    if button == MORE_ROWS:
        shown += SPARE_ROWS
    return min(shown, ROW_CAP)


def posted_count(text: str, default: int) -> int:
    """A count the page posted, or the default when it is not a plain number."""
    if text.isascii() and text.isdigit() and len(text) <= 3:
        return int(text)
    return default


def plain(amount: Decimal) -> str:
    """An amount without trailing zeros, never in exponent form (`30`, `0.5`)."""
    return format(amount.normalize(), "f")


def from_version(current: Version | None) -> Posted:
    """The edit page as it first opens: the current recipe, then spare rows."""
    if current is None:
        return blank()
    rows = tuple(
        Line(line.component, plain(line.amount), line.unit) for line in current.lines
    )
    shown = min(len(rows) + SPARE_ROWS, ROW_CAP)
    return Posted(
        base_medium=current.base_medium,
        target_ph="" if current.target_ph is None else plain(current.target_ph),
        note=current.note,
        reason="",
        based_on=str(current.version_no),
        rows=rows + (Line("", "", ""),) * (shown - len(rows)),
        shown=shown,
        button="",
        new_component="",
        new_unit="",
    )


def blank() -> Posted:
    """A medium with no recipe yet: no rows typed, and spare rows only."""
    return Posted(
        base_medium="",
        target_ph="",
        note="",
        reason="",
        based_on="",
        rows=(Line("", "", ""),) * SPARE_ROWS,
        shown=SPARE_ROWS,
        button="",
        new_component="",
        new_unit="",
    )
