"""U5.1b G5 timing: the growth tables and a list behind each at 10×.

Half the batches are `scripts/timing_10x.py`'s plain ones, which carry the
entries (and are each a line for Weeks to saleable). The rest are families ten
generations deep, made by the services: subcultures in the same unit, stage
changes, `P0` up to `P4`. Everything is dated within the last 6 days, so the
Multiplication table's 12 weeks count every session. Same set-up as
timing_u3_4b.py: `DB_NAME=cucumber_timing`, freshly made and migrated, then
from the repo root (the number is the batches; today is 1,000, 10× is 10,000)

    PYTHONPATH=.:uat .venv/bin/python uat/timing_u5_1b.py 10000
"""

import sys
import uuid
from collections.abc import Callable, Iterable, Sequence
from typing import Any
from urllib.parse import urlencode

import timing_u0_10a as t  # noqa: E402  (sets Django up)
from django.contrib.auth.models import User  # noqa: E402
from django.db import connection  # noqa: E402
from django.urls import reverse  # noqa: E402

from cucumber.batches import growth  # noqa: E402
from cucumber.batches.metrics import Period  # noqa: E402
from cucumber.core.audit import SYSTEM, audited  # noqa: E402
from cucumber.events.moves import stage_change  # noqa: E402
from cucumber.events.services import NewBatch, NewEvent, save_operation  # noqa: E402
from cucumber.events.subculture import (  # noqa: E402
    Session,
    session_batches,
    subculture_session,
)
from scripts import timing_10x as base  # noqa: E402
from scripts import timing_login as login  # noqa: E402

DEPTH = 10  # generations below the top of each family
BATCHES_PER_FAMILY = 20  # so families hold a little over half the batches
FAMILIES_PER_PLANT = 5  # the minimum for a plant's median weeks
TOP_STAGE = "P0"
TOP_MOVES_TO = "P1"
GENERATION_STAGES = ("P1", "P1", "P1", "P2", "P2", "A1", "A1", "P4", "P4", "P4")
MEDIUM = "M001"
UNITS = 10  # in each family batch
TARGET = "< 2 s"  # design §10
ALL_TIME = {"from": "", "to": ""}
CELLS: dict[growth.Growth, Callable[[Iterable[Any]], Sequence[Any]]] = {
    growth.Growth.FACTOR: growth.factor_cells,
    growth.Growth.STAGE: growth.stage_cells,
    growth.Growth.SALEABLE: growth.saleable_cells,
}
NAMES = {
    growth.Growth.FACTOR: "Multiplication",
    growth.Growth.STAGE: "Stages",
    growth.Growth.SALEABLE: "Weeks to saleable",
}


def family(tech: User, plant: int) -> None:
    """A Lab batch moved on a stage, then one subculture per generation."""
    top = NewBatch(
        plant_id=plant,
        origin="intake",
        location_code="lab",
        count_unit="vessel",
        container_type_code="jar",
    )
    operation = uuid.uuid4()
    entry = NewEvent(
        "intake", new_batch=top, qty_in=UNITS, stage_to=TOP_STAGE, media_code=MEDIUM
    )
    save_operation(operation, tech, [entry])
    parent = session_batches(operation).get().pk
    stage_change(uuid.uuid4(), tech, parent, TOP_MOVES_TO)
    for stage in GENERATION_STAGES:
        operation = uuid.uuid4()
        session = Session(
            taken=1,
            children=1,
            per_child=UNITS,
            count_unit="vessel",
            container_type_code="jar",
            media_code=MEDIUM,
            stage_code=stage,
        )
        subculture_session(operation, tech, parent, session)
        parent = session_batches(operation).get().pk


def load(batches: int) -> None:
    families = batches // BATCHES_PER_FAMILY
    plain = batches - families * (DEPTH + 1)
    # The plain batches carry as many entries as U5.1a's whole load.
    events = batches * base.Scale().events_per_batch // plain
    scale = base.Scale(batches=plain, events_per_batch=events)
    with audited(SYSTEM, via=base.LOADED_BY):
        staff = base.make_staff()
        base.seed_reference_rows()
        base.load_plants(scale, staff.tech)
        base.load_batches(1, plain, events, scale, staff.tech, medium=MEDIUM)
    plants = base.column("SELECT id FROM plants ORDER BY id")
    for number in range(families):
        family(staff.tech, plants[number // FAMILIES_PER_PLANT])
        if number % 50 == 49:
            sys.stderr.write(f"{number + 1} of {families} families\n")
    base.run_sql("ANALYZE")


def line_size(cell: object) -> int:
    """The rows behind a table's line."""
    for name in ("sessions", "entered", "lines"):
        if hasattr(cell, name):
            return int(getattr(cell, name))
    raise TypeError(cell)


def pages(admin: User) -> list[tuple[str, str]]:
    """Each table on all time, then the longest list behind each."""
    tables, lists = [], []
    for by, cells in CELLS.items():
        query = urlencode({"by": by.value, **ALL_TIME})
        tables.append((f"{NAMES[by]}, all time", f"{reverse('metrics')}?{query}"))
        found = cells(growth.READS[by](admin, Period(None, None)))
        longest = max(found, key=line_size)  # fails loudly if the load made none
        unit = getattr(longest, "count_unit", "")
        query = urlencode(
            {"by": by.value, "key": longest.key, "unit": unit, **ALL_TIME}
        )
        name = (
            f"{NAMES[by]} list, longest "
            f"({line_size(longest):,} rows; {len(found):,} lines in the table)"
        )
        lists.append((name, f"{reverse('metrics_batches')}?{query}"))
    return tables + lists


def main() -> None:
    base.check_database(connection.settings_dict["NAME"])
    batches = int(sys.argv[1])
    with connection.cursor() as cursor:
        cursor.execute("SET statement_timeout = 0")
        load(batches)
        admin = login.load(login.LoginScale())[0]
        cursor.execute(f"SET statement_timeout = '{t.STATEMENT_LIMIT_SECONDS}s'")
    timed = pages(admin)
    slowest = t.Slowest()
    rows = ["| Page, as Admin | Queries | Median | p95 | Target (p95) |"]
    rows.append("|---|--:|--:|--:|--|")
    sizes = []
    with connection.execute_wrapper(slowest):
        client = login.log_in(admin)
        for name, url in timed:
            rows.append(f"{t.page_row(slowest, client, name, url)} {TARGET} |")
            sizes.append(f"- {name}: {len(client.get(url).content) / 1024:,.0f} KB")
    loaded = base.column("SELECT count(*) FROM batches")[0]
    events = base.column("SELECT count(*) FROM events")[0]
    sys.stdout.write(
        f"Loaded: {loaded:,} batches, {batches // BATCHES_PER_FAMILY:,} families "
        f"{DEPTH} generations deep, {events:,} entries.\n\n"
        + "\n".join(rows)
        + "\n\n## Page sizes\n\n"
        + "\n".join(sizes)
        + f"\n\n## Slowest statements (the limit is {t.STATEMENT_LIMIT_SECONDS} s)\n\n"
        f"{slowest.table()}\n"
    )


if __name__ == "__main__":
    main()
