"""The one transaction that writes the plan (U1.10a design §4.3)."""

from dataclasses import dataclass
from datetime import date
from pathlib import Path

from django.contrib.auth.models import User

# Re-exported on purpose: the tests replace these names (G2 contract).
from cucumber.batches.services import start_batch as start_batch
from cucumber.events.services import save_operation as save_operation
from cucumber.v2import.plan import Plan
from cucumber.v2import.plan import make_plan as make_plan

NOT_BUILT = "U1.10a G3"


class ImportRefused(Exception):
    """A refusal in words for the Owner (design §6): the run stops, nothing written."""


@dataclass(frozen=True)
class SkuTotal:
    label: str  # a V.2 SKU, or "PLT-… name" for a plant without one
    v2_total: int
    cucumber_total: int


@dataclass(frozen=True)
class Result:
    plan: Plan
    committed: bool
    totals: tuple[SkuTotal, ...]

    @property
    def matches(self) -> bool:
        return all(t.v2_total == t.cucumber_total for t in self.totals)


def check_owner_role() -> None:
    """Refuse unless `current_user` is `cucumber_owner` (the migrate service)."""
    raise NotImplementedError(NOT_BUILT)


def check_app_stopped() -> None:
    """Refuse while a `cucumber_app` session is active or idle in a transaction."""
    raise NotImplementedError(NOT_BUILT)


def check_admin(username: str) -> User:
    """The active Admin named by `--as`, or `ImportRefused`."""
    raise NotImplementedError(NOT_BUILT)


def run_import(export_dir: Path, admin: User, today: date, *, commit: bool) -> Result:
    """Dry run (read-only transaction) or the real run (locked, one transaction)."""
    raise NotImplementedError(NOT_BUILT)
