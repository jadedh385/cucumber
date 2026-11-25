"""Saving a media recipe as a new version (U3.4a design §4.1).

Steps, in order, nothing written before step 5:

1. `require(by, EDIT_MEDIA)`;
2. the inputs, tidied and parsed (text limits, amount and pH patterns);
3. the rules that need no database;
4. `database_refusals()` and `audited(by)`;
5. lock the media code, check it is on and that `based_on` is still the
   latest version (F1);
6. each row's component and unit active or carried over (F5); a save that
   changes nothing is refused (F11);
7. insert the version, then its lines.

`require` and `audited` are imported by name at G3, so a test can replace
them and see that order.
"""

from dataclasses import dataclass

from django.contrib.auth.models import User

RECIPE_MAX_LINES = 30


@dataclass(frozen=True)
class Line:
    """One recipe row, as posted: amount and unit still as typed."""

    component: str
    amount: str
    unit: str


@dataclass(frozen=True)
class Recipe:
    """What the person typed; the service tidies and checks it (step 2)."""

    base_medium: str
    target_ph: str
    note: str
    lines: tuple[Line, ...]


@dataclass(frozen=True)
class VersionSaved:
    media_code: str
    version_no: int


def save_version(
    by: User,
    media_code: str,
    recipe: Recipe,
    *,
    reason: str,
    based_on: str | int | None,
) -> VersionSaved:
    """Save `recipe` as the code's next version (AC2, AC4, AC5)."""
    raise NotImplementedError("U3.4a G3")
