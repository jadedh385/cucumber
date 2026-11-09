"""U1.3 AC7–AC10, AC12, design §3, §7: what a batch counts, at the database.

`batches 0003` adds `count_unit`, `container_type_code` and
`plants_per_vessel`, three checks and two triggers. Every rule here is the
database's own, so it holds for the app, the owner and the V.2 import alike.
The scan at the end proves no app code changes a batch's unit after insert.

Red until G3: the columns, checks and triggers don't exist yet.
"""

import ast
import re
from pathlib import Path

import psycopg
import pytest
from django.db import DatabaseError, transaction

from cucumber.core.tests.rows import (
    AppConnection,
    fetch_one,
    make_batch,
    make_plant,
    refused_by,
    update,
)
from cucumber.core.tests.stock import make_staff, restore_reference_rows
from cucumber.references.fixed import SEED_STAGE, CountUnit

FOUR_UNITS = ["plant", "vessel", "mg", "seed"]
NOT_VESSELS = ["plant", "mg", "seed"]


def unit_of(batch: int) -> str:
    return str(fetch_one("SELECT count_unit FROM batches WHERE id = %s", [batch])[0])


# ----------------------------------------------------------- the unit (AC7)
@pytest.mark.django_db
def test_ac7_the_count_units_are_the_four_the_owner_chose() -> None:
    """G0 Q1 a and Q2 b: plant, vessel, mg, and seed."""
    assert CountUnit.values == FOUR_UNITS
    assert CountUnit("seed").label == "Seed"


@pytest.mark.django_db
@pytest.mark.parametrize("unit", FOUR_UNITS)
def test_ac7_each_of_the_four_units_is_accepted(
    plant: int, user: int, unit: str
) -> None:
    batch = make_batch(plant, user, count_unit=unit)

    assert unit_of(batch) == unit


@pytest.mark.django_db
def test_ac7_a_fifth_unit_is_refused(plant: int, user: int) -> None:
    with refused_by("batch_count_unit_valid"):
        make_batch(plant, user, count_unit="gram")


@pytest.mark.django_db
def test_ac12_the_check_lists_exactly_the_fixed_units() -> None:
    """Built from `CountUnit.values`, so a new unit asks for a migration."""
    definition = str(
        fetch_one(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint"
            " WHERE conname = 'batch_count_unit_valid'"
        )[0]
    )

    assert sorted(re.findall(r"'([a-z]+)'::text", definition)) == sorted(FOUR_UNITS)


@pytest.mark.django_db
def test_ac7_the_owner_cannot_change_a_batch_s_unit(plant: int, user: int) -> None:
    batch = make_batch(plant, user, count_unit="vessel")

    with refused_by("batch_count_unit_fixed"):
        update("batches", batch, {"count_unit": "plant"})


@pytest.mark.django_db
def test_ac7_saving_the_same_unit_again_is_not_a_change(plant: int, user: int) -> None:
    batch = make_batch(plant, user, count_unit="vessel")

    update("batches", batch, {"count_unit": "vessel", "live_count": 0})

    assert unit_of(batch) == "vessel"


def test_ac7_the_app_cannot_change_a_batch_s_unit(app_db: AppConnection) -> None:
    restore_reference_rows()
    tech = make_staff("tech_1", "tech")
    batch = make_batch(make_plant(tech.pk), tech.pk, count_unit="vessel")

    with pytest.raises(psycopg.Error) as caught, app_db.transaction():
        app_db.execute(
            "SELECT set_config('cucumber.actor_id', %s, true)", [str(tech.pk)]
        )
        app_db.execute("UPDATE batches SET count_unit = 'plant' WHERE id = %s", [batch])

    # The trigger, or no UPDATE grant on the column: either way, never changed.
    no_grant = isinstance(caught.value, psycopg.errors.InsufficientPrivilege)
    assert no_grant or caught.value.diag.constraint_name == "batch_count_unit_fixed"


# --------------------------------------------- container and estimate (AC8, AC9)
@pytest.mark.django_db
def test_ac8_a_batch_needs_a_container_type(plant: int, user: int) -> None:
    with pytest.raises(DatabaseError) as caught, transaction.atomic():
        make_batch(plant, user, container_type_code=None)

    cause = caught.value.__cause__
    assert isinstance(cause, psycopg.errors.NotNullViolation), caught.value
    assert cause.diag.column_name == "container_type_code"


@pytest.mark.django_db
@pytest.mark.parametrize("unit", NOT_VESSELS)
def test_ac9_only_a_vessel_batch_may_carry_an_estimate(
    plant: int, user: int, unit: str
) -> None:
    with refused_by("batch_estimate_vessel_only"):
        make_batch(plant, user, count_unit=unit, plants_per_vessel=5)


@pytest.mark.django_db
def test_ac9_an_estimate_is_at_least_one(plant: int, user: int) -> None:
    with refused_by("batch_estimate_vessel_only"):
        make_batch(plant, user, count_unit="vessel", plants_per_vessel=0)


@pytest.mark.django_db
def test_ac9_a_vessel_batch_keeps_its_estimate_and_counts_vessels(
    plant: int, user: int
) -> None:
    batch = make_batch(
        plant, user, count_unit="vessel", plants_per_vessel=5, live_count=12
    )

    row = fetch_one(
        "SELECT live_count, plants_per_vessel FROM batches WHERE id = %s", [batch]
    )
    assert row == (12, 5)


# ------------------------------------------------------------ seed lots (AC10)
@pytest.mark.django_db
@pytest.mark.parametrize("unit", ["plant", "vessel"])
def test_ac10_a_seed_lot_never_counts_plants_or_vessels(
    plant: int, user: int, unit: str
) -> None:
    with refused_by("batch_seed_lot_unit"):
        make_batch(plant, user, stage_code=SEED_STAGE, count_unit=unit)


@pytest.mark.django_db
@pytest.mark.parametrize("unit", ["mg", "seed"])
def test_ac10_a_seed_lot_counts_in_mg_or_seeds(
    plant: int, user: int, unit: str
) -> None:
    batch = make_batch(plant, user, stage_code=SEED_STAGE, count_unit=unit)

    assert unit_of(batch) == unit


@pytest.mark.django_db
def test_ac10_no_batch_changes_into_s0(plant: int, user: int) -> None:
    batch = make_batch(plant, user, stage_code="P1", count_unit="mg")

    with refused_by("batch_seed_stage_fixed"):
        update("batches", batch, {"stage_code": SEED_STAGE})


@pytest.mark.django_db
def test_ac10_a_seed_lot_never_leaves_s0(plant: int, user: int) -> None:
    batch = make_batch(plant, user, stage_code=SEED_STAGE, count_unit="mg")

    with refused_by("batch_seed_stage_fixed"):
        update("batches", batch, {"stage_code": "P0"})


@pytest.mark.django_db
def test_ac10_other_stage_changes_are_still_allowed(plant: int, user: int) -> None:
    batch = make_batch(plant, user, location_code="lab", stage_code="P1")

    update("batches", batch, {"stage_code": "P2"})

    assert fetch_one("SELECT stage_code FROM batches WHERE id = %s", [batch]) == ("P2",)


# ---------------------------------------------------- the raw helper (review F1)
@pytest.mark.django_db
def test_f1_the_raw_batch_helper_gives_the_forward_fill(plant: int, user: int) -> None:
    """`rows.make_batch`'s defaults equal 0003's fill, so its undo allows them."""
    grown = make_batch(plant, user, location_code="lab", stage_code="P2")
    seeds = make_batch(plant, user, stage_code=SEED_STAGE)

    columns = "count_unit, container_type_code, plants_per_vessel"
    query = f"SELECT {columns} FROM batches WHERE id = %s"  # noqa: S608 (constant)
    assert fetch_one(query, [grown]) == ("plant", "jar", None)
    assert fetch_one(query, [seeds]) == ("mg", "jar", None)


# ------------------------------------------- no code path changes the unit (AC7)
CODE = Path(__file__).resolve().parents[2]  # the `cucumber` package
LEFT_OUT = ("migrations", "tests")
UNIT = "count_unit"
SQL_SETS_UNIT = re.compile(
    r"\bUPDATE\s+batches\s+SET\b[^;]*\bcount_unit\s*=", re.IGNORECASE | re.DOTALL
)
UPDATES = {"update", "update_or_create", "bulk_update"}


def app_code() -> list[Path]:
    return sorted(
        path
        for path in CODE.rglob("*.py")
        if not set(path.relative_to(CODE).parts[:-1]) & set(LEFT_OUT)
    )


def unit_changes(source: str) -> list[int]:
    """Lines that would change a stored unit: an update naming it, an
    assignment to `.count_unit`, or SQL that sets it."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            names = {keyword.arg for keyword in node.keywords}
            listed = [
                arg.value
                for arg in ast.walk(node)
                if isinstance(arg, ast.Constant) and arg.value == UNIT
            ]
            if node.func.attr in UPDATES and (UNIT in names or listed):
                found.append(getattr(node, "lineno", 0))
        targets = node.targets if isinstance(node, ast.Assign) else []
        if isinstance(node, ast.AugAssign | ast.AnnAssign):
            targets = [node.target]
        found += [
            getattr(node, "lineno", 0)
            for target in targets
            if isinstance(target, ast.Attribute) and target.attr == UNIT
        ]
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if SQL_SETS_UNIT.search(node.value):
                found.append(getattr(node, "lineno", 0))
    return found


def test_ac7_no_app_code_changes_a_batch_s_unit() -> None:
    found = [
        f"{path.relative_to(CODE)}:{line}"
        for path in app_code()
        for line in unit_changes(path.read_text(encoding="utf-8"))
    ]

    assert found == []


@pytest.mark.parametrize(
    "source",
    [
        "Batch.objects.filter(pk=1).update(count_unit='mg')",
        "batch.count_unit = 'mg'",
        "Batch.objects.bulk_update(rows, ['count_unit'])",
        'run("UPDATE batches SET live_count = 0, count_unit = %s")',
    ],
)
def test_ac7_the_scan_finds_each_way_of_changing_it(source: str) -> None:
    assert unit_changes(source) == [1]


def test_ac7_the_scan_lets_a_new_batch_name_its_unit() -> None:
    assert unit_changes("Batch.objects.create(count_unit='mg')") == []


def test_ac7_the_scan_reads_the_app_code() -> None:
    scanned = {str(path.relative_to(CODE)) for path in app_code()}

    assert "events/services.py" in scanned
    assert "batches/services.py" in scanned
    assert not [path for path in scanned if "/tests/" in path]
