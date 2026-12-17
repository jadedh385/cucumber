"""The two lists nobody can change: event actions and count units (U0.9 design §4).

They are in code, not a table: stock sums, the event shapes and the projection
are written against these values. Changing one changes a database check, so
`makemigrations --check` asks for a migration, and that needs its own G0
(U0.9 AC15, AC16). This module imports no app models, so the projection can
import it without a cycle.
"""

from django.db import models
from django.utils.translation import gettext as _
from django.utils.translation import ngettext


class Action(models.TextChoices):
    """The fifteen event actions. The labels stay Django's own (design §4, M2)."""

    INTAKE = "intake"
    SUBCULTURE = "subculture"
    STAGE_CHANGE = "stage_change"
    COUNT = "count"
    CONTAMINATION = "contamination"
    SPLIT = "split"
    QUARANTINE = "quarantine"
    RELEASE = "release"
    TRANSFER = "transfer"
    OUT = "out"
    LOSS = "loss"
    CLOSE = "close"
    CORRECTION = "correction"
    VOID = "void"
    SALE = "sale"  # U1.4a: channel and order ID, no price (D-28)


class CountUnit(models.TextChoices):
    """What a batch's count counts: D-22, with `seed` added at U1.3 G0 (Q2)."""

    PLANT = "plant", "Plant"
    VESSEL = "vessel", "Vessel"
    MG = "mg", "mg"  # old lots only; no new batch starts in mg (U5.10)
    SEED = "seed", "Seed"


# U1.3 AC10: a seed lot's stage; the only place outside lists that names it.
SEED_STAGE = "S0"

# U1.6 F3 (U0.2 §3): a Lab batch before this stage grows on a medium.
MEDIUM_UNTIL_STAGE = "P4"

# U5.1b F16: a batch at this stage or higher can be sold.
SALEABLE_STAGE = "P4"

# U5.2 F6 (T-2, spec Q6 a): the minimum for a plant with none of its own.
DEFAULT_MIN_SALEABLE_QTY = 1


def count_words(unit: str, qty: int, is_about: bool = False) -> str:
    """A count with its unit's words: `1 plant`, `12 vessels`, `250 mg` (U1.3 §5);
    an estimate reads `about 60 plants` (U5.8a F5)."""
    return about(_count_words(unit, qty), is_about)


def about(words: object, is_estimate: bool) -> str:
    """`about 60 plants` for an estimate, the words as they are otherwise
    (U5.8a F5). The one place "about" is worded; the template filter is this."""
    return _("about %(words)s") % {"words": words} if is_estimate else str(words)


def _count_words(unit: str, qty: int) -> str:
    match unit:
        case CountUnit.PLANT:
            return ngettext("%(n)d plant", "%(n)d plants", qty) % {"n": qty}
        case CountUnit.VESSEL:
            return ngettext("%(n)d vessel", "%(n)d vessels", qty) % {"n": qty}
        case CountUnit.SEED:
            return ngettext("%(n)d seed", "%(n)d seeds", qty) % {"n": qty}
        case _:
            return f"{qty} mg"
