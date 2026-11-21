"""The one transaction that writes the plan (U1.10a design §4.3).

Every write goes through the house services, as the named Admin, nested in
one `audited(…, via="v2_import")` block: a refusal anywhere rolls back all of
it (AC12). The dry run is the same block made read-only, so PostgreSQL itself
refuses any write and any id (AC11, F7).
"""

import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path

import psycopg
from django.contrib.auth.models import User
from django.db import OperationalError, connection

from cucumber.accounts.permissions import Role, standing
from cucumber.batches.models import Batch

# Re-exported on purpose: the tests replace these names (G2 contract).
from cucumber.batches.services import Start
from cucumber.batches.services import start_batch as start_batch
from cucumber.core.audit import audited
from cucumber.core.dates import BANGKOK
from cucumber.events.models import Action
from cucumber.events.services import NewEvent, close, correct
from cucumber.events.services import save_operation as save_operation
from cucumber.plants.lifecycle import Move, StatusChange, change_status
from cucumber.plants.models import PlantStatus
from cucumber.plants.services import NewPlant, insert_plant
from cucumber.references.lists import ListName
from cucumber.references.services import add_item
from cucumber.v2import.export import Export, read_export
from cucumber.v2import.plan import LOCATION, Plan, PlannedBatch, what_is_loaded
from cucumber.v2import.plan import make_plan as make_plan

VIA = "v2_import"  # every audit row of the load says so (design §7)
OWNER_ROLE = "cucumber_owner"
APP_ROLE = "cucumber_app"
WRONG_DATE = "correction_wrong_date"  # the reason on each date Correction (AC8)
V2_HOUR = time(12)  # F10: a V.2 date has no time; loaded at noon Bangkok
BUSY = "Something else is writing. Stop the app and run again."
# A Correction may not be dated after the load (+ 5 minutes): a V.2 day that is
# today is loaded a minute before now, not at noon.
NOT_AFTER_NOW = timedelta(minutes=1)


class ImportRefused(Exception):
    """A refusal in words for the Owner (design §6): the run stops, nothing written."""


@dataclass(frozen=True)
class SkuTotal:
    label: str  # the V.2 SKU
    v2_total: int
    cucumber_total: int


@dataclass(frozen=True)
class Result:
    plan: Plan
    committed: bool
    totals: tuple[SkuTotal, ...]
    export: Export  # the files this run read: the report's hashes describe these
    requested_commit: bool  # `--commit` was asked; `committed` says it happened

    @property
    def matches(self) -> bool:
        return all(t.v2_total == t.cucumber_total for t in self.totals)


# ------------------------------------------------------ who, where and when


def check_owner_role() -> None:
    """Refuse unless `current_user` is `cucumber_owner` (the migrate service)."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_user")
        row = cursor.fetchone()
    if row is None or row[0] != OWNER_ROLE:
        raise ImportRefused("Run this as cucumber_owner (the migrate service).")


def check_app_stopped() -> None:
    """Refuse while a `cucumber_app` session is in a transaction.

    The owner cannot read another role's `state`, but every role can see
    `pg_locks`: a session holds its `virtualxid` lock only while a transaction
    is open, so an idle connection between requests passes. The `LOCK` in
    the real run stays the true guard.
    """
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT 1 FROM pg_locks l JOIN pg_stat_activity a ON a.pid = l.pid"
            " WHERE a.usename = %s AND l.locktype = 'virtualxid'"
            " AND l.pid <> pg_backend_pid() LIMIT 1",
            [APP_ROLE],
        )
        busy = cursor.fetchone()
    if busy is not None:
        raise ImportRefused("The app is still connected. Stop the app first.")


def check_admin(username: str) -> User:
    """The active Admin named by `--as`, or `ImportRefused`."""
    user = User.objects.filter(username=username).first()
    if user is not None:
        current = standing(user)
        if current.is_active and current.role is Role.ADMIN:
            return user
    raise ImportRefused(f'"--as {username}": the account is not an active Admin.')


# ------------------------------------------------------------------ the run


def run_import(export_dir: Path, admin: User, today: date, *, commit: bool) -> Result:
    """Dry run (read-only transaction) or the real run (locked, one transaction).

    A plan with a rejected row, or totals that do not match, is returned
    unwritten, also with `commit`.
    """
    export = read_export(export_dir, today)
    try:
        with audited(admin, via=VIA), connection.cursor() as cursor:
            if commit:
                # The app's lock order; conflicts with itself, so one import at a time.
                cursor.execute(
                    "LOCK TABLE plants, batches, events IN SHARE ROW EXCLUSIVE MODE"
                )
            else:
                cursor.execute("SET TRANSACTION READ ONLY")
            plan = make_plan(export, today, already=what_is_loaded())
            planned = {b.key: b.final_qty for b in plan.batches}
            unwritten = Result(plan, False, _totals(plan, planned), export, commit)
            if not commit or plan.rejected or not unwritten.matches:
                return unwritten
            batch_ids = _write(plan, admin)
            totals = _checked_totals(plan, batch_ids)
            return Result(plan, True, totals, export, commit)
    except OperationalError as error:
        if isinstance(error.__cause__, psycopg.errors.LockNotAvailable):
            raise ImportRefused(BUSY) from error
        raise


def _write(plan: Plan, admin: User) -> dict[str, int]:
    """Genera, plants (Portfolio ones promoted with their V.2 SKU), then batches."""
    for genus in plan.genera_to_add:
        add_item(admin, ListName.GENERA, genus.code, genus.name)
    plant_ids = dict(plan.existing)
    for planned in plan.plants:
        form = NewPlant(
            genus_code=planned.genus_code,
            full_name=planned.name,
            held=True,
            source=planned.source,
            notes=planned.notes,
        )
        plant, _ = insert_plant(admin, form)
        plant_ids[planned.v2_sku] = plant.pk
        if planned.status == PlantStatus.PORTFOLIO:
            change = StatusChange(
                Move.PROMOTE, from_status=PlantStatus.COLLECTION, sku=planned.v2_sku
            )
            change_status(admin, plant.pk, change)
    latest = datetime.now(BANGKOK) - NOT_AFTER_NOW
    in_plant_order = sorted(plan.batches, key=lambda b: plant_ids[b.v2_sku])
    return {
        b.key: _write_batch(b, plant_ids[b.v2_sku], admin, latest)
        for b in in_plant_order
    }


def _write_batch(
    batch: PlannedBatch, plant_id: int, admin: User, latest: datetime
) -> int:
    """Start, Count, the date Corrections (Intake first, F8), then the Close."""
    start = Start(
        location_code=LOCATION,
        stage_code=batch.stage,
        count_unit=batch.unit,
        container_type_code=batch.container,
        qty=batch.intake.qty,
        media_code=batch.media,
        note=batch.note,
    )
    started = start_batch(uuid.uuid4(), admin, plant_id, start)
    batch_id, intake_id = started.batch_ids[0], started.event_ids[0]
    # Only Corrections carry the V.2 dates: they are exempt from the 7-day rule.
    if batch.intake.day is not None:
        correct(
            admin, intake_id, WRONG_DATE, occurred_at=_v2_time(batch.intake.day, latest)
        )
    if batch.count is not None and batch.count.day is not None:
        entry = NewEvent(Action.COUNT, batch_id=batch_id, counted_qty=batch.count.qty)
        count_id = save_operation(uuid.uuid4(), admin, [entry]).event_ids[0]
        correct(
            admin, count_id, WRONG_DATE, occurred_at=_v2_time(batch.count.day, latest)
        )
    if batch.close:
        close(uuid.uuid4(), admin, batch_id)  # last: a Correction needs it open (Q2)
    return batch_id


def _v2_time(day: date, latest: datetime) -> datetime:
    """Noon Bangkok of the V.2 day, but never later than `latest` (today's rows)."""
    return min(datetime.combine(day, V2_HOUR, tzinfo=BANGKOK), latest)


def _checked_totals(plan: Plan, batch_ids: dict[str, int]) -> tuple[SkuTotal, ...]:
    """Every batch read back; one wrong count refuses the whole load (AC12)."""
    live = dict(
        Batch.objects.filter(pk__in=batch_ids.values()).values_list("id", "live_count")
    )
    counted = {key: live[batch_id] for key, batch_id in batch_ids.items()}
    for batch in plan.batches:
        if counted[batch.key] != batch.final_qty:
            raise ImportRefused(
                f"{batch.key}: Cucumber counts {counted[batch.key]}, the plan said"
                f" {batch.final_qty}. Nothing was written."
            )
    return _totals(plan, counted)


def _totals(plan: Plan, counted: dict[str, int]) -> tuple[SkuTotal, ...]:
    """Per V.2 SKU, over the batches this run loads (AC16)."""
    v2: dict[str, int] = defaultdict(int)
    cucumber: dict[str, int] = defaultdict(int)
    for batch in plan.batches:
        v2[batch.v2_sku] += batch.v2_latest
        cucumber[batch.v2_sku] += counted[batch.key]
    return tuple(SkuTotal(sku, v2[sku], cucumber[sku]) for sku in v2)
