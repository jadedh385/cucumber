"""U1.10a AC2–AC10 (design §4.2): what the plan says it would write.

The plan is pure Python over the rows plus read-only lookups, so these tests
need a database only for the genus rows (seeded by migrations) and no
committed data. Fixture facts are in `support.py` and `fixtures/export`.
"""

from datetime import date
from pathlib import Path

import pytest

from cucumber.core.tests.rows import make_user, run
from cucumber.core.tests.trail import NO_LONGER_USED, as_system, named_in_sql
from cucumber.v2import.plan import (
    Plan,
    PlannedBatch,
    PlannedPlant,
    make_plan,
    repeat_key,
)
from cucumber.v2import.tests.support import (
    HOYA,
    HOYA_ROWS,
    INVENTORY,
    INVENTORY_ROWS,
    PLANT_ROWS,
    PLANTS,
    TODAY,
    edit_mapping,
    export_copy,
    read_ok,
    set_cell,
)

pytestmark = pytest.mark.django_db

BATCH_KEYS = {
    "PHL001/001/P2",
    "PHL002/001/P1",
    "PHL002/002/P2",
    "PHL003/001/P1",
    "ALC002/001/P1",
    "MON001/001/P0",
    "MON002/001/P0",
    "PGC001/001/P1",
    "PGC002/001+002/P0",
    "PGC003/001/P0",
    "ANT001/001/P0",
    "WWS001/001/P1",
}


def planned(folder: Path) -> Plan:
    return make_plan(read_ok(folder), TODAY)


def plants_of(plan: Plan) -> dict[str, PlannedPlant]:
    return {p.v2_sku: p for p in plan.plants}


def batches_of(plan: Plan) -> dict[str, PlannedBatch]:
    return {b.key: b for b in plan.batches}


@pytest.fixture
def plan(tmp_path: Path) -> Plan:
    return planned(export_copy(tmp_path))


# ------------------------------------------------------------------ AC2


def test_ac2_every_row_has_exactly_one_outcome(plan: Plan) -> None:
    expected = (
        {(INVENTORY, n) for n in range(1, INVENTORY_ROWS + 1)}
        | {(PLANTS, n) for n in range(1, PLANT_ROWS + 1)}
        | {(HOYA, n) for n in range(1, HOYA_ROWS + 1)}
    )

    assert set(plan.outcomes) == expected  # a dict: none can have two


def test_ac2_a_duplicate_name_row_is_merged_naming_the_row_it_joined(
    plan: Plan,
) -> None:
    outcome = plan.outcomes[(PLANTS, 5)]  # PHL005 = PHL004 after case and spaces

    assert outcome.kind == "merged"
    assert "PHL004" in outcome.detail


def test_ac2_a_clean_plan_has_nothing_rejected(plan: Plan) -> None:
    assert plan.rejected == {}


def test_ac2_a_rejected_row_carries_its_words(tmp_path: Path) -> None:
    folder = export_copy(tmp_path)
    edit_mapping(folder, 'MON002 = "Obliqua"', "")  # "?" with no rename

    plan = planned(folder)

    rejected = plan.rejected[(PLANTS, 9)]
    assert rejected.detail  # words for the Owner, not a blank


# ------------------------------------------------------------------ AC3


def test_ac3_the_genus_word_is_taken_off_the_front_of_the_name(plan: Plan) -> None:
    plants = plants_of(plan)

    assert plants["PHL001"].name == "Gloriosum"
    assert plants["ALC001"].name == "Zebrina"
    assert plants["HYA001"].name == "Carnosa"


def test_ac3_the_genus_list_name_wins_so_another_monstera_keeps_its_name(
    plan: Plan,
) -> None:
    # DG-6: MON's name is "Monstera Deliciosa", so "Monstera Karstenianum"
    # does not start with the genus word and keeps it.
    assert plants_of(plan)["MON001"].name == "Monstera Karstenianum"


def test_ac3_a_question_mark_name_takes_its_rename(plan: Plan) -> None:
    plant = plants_of(plan)["MON002"]

    assert (plant.name, plant.renamed_from) == ("Obliqua", "?")


def test_ac3_a_name_that_is_only_the_genus_takes_its_rename(plan: Plan) -> None:
    plant = plants_of(plan)["PGC003"]

    assert (plant.name, plant.renamed_from) == ("Moranensis", "Pinguicula")


def test_ac3_a_genus_only_name_with_no_rename_is_rejected(tmp_path: Path) -> None:
    folder = export_copy(tmp_path)
    edit_mapping(folder, 'PGC003 = "Moranensis"', "")

    assert (PLANTS, 12) in planned(folder).rejected


def test_ac3_a_duplicate_name_is_not_created_twice(plan: Plan) -> None:
    assert "PHL005" not in plants_of(plan)
    assert len(plan.plants) == PLANT_ROWS - 1 + HOYA_ROWS


def test_ac3_the_genera_the_database_lacks_are_listed_to_add(plan: Plan) -> None:
    added = {g.code: g.name for g in plan.genera_to_add}

    assert added == {
        "MON": "Monstera Deliciosa",  # the mapping's name (DG-6)
        "PGC": "Pinguicula",
        "ANT": "Antigonum",
        "WWS": "Welwitschia",  # tidied
    }


def test_ac3_the_plan_names_the_genus_of_each_plant(plan: Plan) -> None:
    assert plants_of(plan)["PGC001"].genus_code == "PGC"


# -------------------------------------------------------------- AC4, AC5


def test_ac4_a_plant_with_no_inventory_row_is_a_collection_plant(plan: Plan) -> None:
    plant = plants_of(plan)["PHL004"]

    assert (plant.status, plant.source) == ("collection", "propagated")
    assert not [b for b in plan.batches if b.v2_sku == "PHL004"]


def test_ac4_a_plant_whose_only_group_ends_at_zero_is_collection(plan: Plan) -> None:
    assert plants_of(plan)["ALC001"].status == "collection"


def test_ac5_a_plant_with_a_loaded_batch_is_portfolio_and_own_grown(
    plan: Plan,
) -> None:
    stocked = {p.v2_sku for p in plan.plants if p.status == "portfolio"}

    assert stocked == {
        "PHL001", "PHL002", "PHL003", "ALC002", "MON001", "MON002",
        "PGC001", "PGC002", "PGC003", "ANT001", "WWS001",
    }  # fmt: skip
    assert {plants_of(plan)[s].source for s in stocked} == {"propagated"}


def test_ac5_a_bought_plant_is_collection_with_source_purchase_and_keeps_its_batch(
    tmp_path: Path,
) -> None:
    folder = export_copy(tmp_path)
    edit_mapping(folder, "bought = []", 'bought = ["PHL003"]')

    plan = planned(folder)

    plant = plants_of(plan)["PHL003"]
    assert (plant.status, plant.source) == ("collection", "purchase")
    assert "PHL003/001/P1" in batches_of(plan)


def test_ac4_the_hoya_plants_load_as_collection_with_source_unknown(
    plan: Plan,
) -> None:
    hoya = [p for p in plan.plants if p.genus_code == "HYA"]

    assert {p.v2_sku for p in hoya} == {"HYA001", "HYA002", "HYA004"}
    assert {(p.status, p.source) for p in hoya} == {("collection", "unknown")}
    assert not [b for b in plan.batches if b.v2_sku.startswith("HYA")]


# ------------------------------------------------------------------ AC6


def test_ac6_only_a_collection_plant_keeps_its_v2_sku_in_the_note(plan: Plan) -> None:
    plants = plants_of(plan)

    assert "V.2 SKU PHL004" in plants["PHL004"].notes
    assert "V.2 SKU HYA001" in plants["HYA001"].notes
    assert "V.2 SKU" not in plants["PHL001"].notes  # its SKU goes into `skus`


def test_the_introduction_date_and_column_1_go_into_the_note(plan: Plan) -> None:
    notes = plants_of(plan)["MON001"].notes

    assert "Introduced 8/8/2026" in notes
    assert "contaminated" in notes


# ---------------------------------------------------------------- AC7


def test_ac7_one_batch_per_sku_batch_and_stage_and_zero_groups_are_skipped(
    plan: Plan,
) -> None:
    assert set(batches_of(plan)) == BATCH_KEYS


def test_ac7_a_zero_group_rows_are_merged_into_the_plant_note(plan: Plan) -> None:
    for row in (7, 8):  # ALC001, ends at 0
        outcome = plan.outcomes[(INVENTORY, row)]
        assert outcome.kind == "merged"
        assert "plant note" in outcome.detail


def test_ac7_location_unit_container_and_stage_are_the_decided_ones(
    plan: Plan,
) -> None:
    batch = batches_of(plan)["PHL001/001/P2"]

    assert (batch.unit, batch.container, batch.stage) == ("plant", "flask_250ml", "P2")


def test_ac7_media_is_the_earliest_row_s_and_a_blank_takes_the_mapping_default(
    plan: Plan,
) -> None:
    batches = batches_of(plan)

    assert batches["PHL001/001/P2"].media == "M001"
    assert batches["PHL003/001/P1"].media == "G001"  # blank in the export


def test_ac7_the_pgc002_merge_is_one_batch_closed_after_count_zero(plan: Plan) -> None:
    batch = batches_of(plan)["PGC002/001+002/P0"]

    assert (batch.intake.qty, batch.intake.day) == (9, date(2026, 10, 7))
    assert batch.count is not None
    assert (batch.count.qty, batch.count.day) == (0, date(2026, 10, 12))
    assert batch.close is True
    assert batch.media == "M003"
    assert "M002" in batch.note  # the other batch's medium


def test_ac7_only_the_merged_batch_is_closed(plan: Plan) -> None:
    assert [b.key for b in plan.batches if b.close] == ["PGC002/001+002/P0"]


# ---------------------------------------------------------------- AC8


def test_ac8_intake_is_the_earliest_updated_when_initial_is_zero_and_count_the_latest(
    plan: Plan,
) -> None:
    batch = batches_of(plan)["PHL001/001/P2"]

    assert (batch.intake.qty, batch.intake.day, batch.intake.row) == (
        12, date(2026, 9, 1), 1,
    )  # fmt: skip
    assert batch.count is not None
    assert (batch.count.qty, batch.count.day, batch.count.row) == (
        10, date(2026, 9, 15), 2,
    )  # fmt: skip


def test_ac8_intake_is_the_earliest_initial_when_it_is_above_zero(plan: Plan) -> None:
    batch = batches_of(plan)["PHL002/001/P1"]

    assert batch.intake.qty == 20
    assert batch.count is not None and batch.count.qty == 16


def test_ac8_a_one_row_group_gets_an_intake_and_no_count(plan: Plan) -> None:
    batch = batches_of(plan)["PHL003/001/P1"]

    assert batch.count is None
    assert (batch.intake.qty, batch.intake.day) == (6, date(2026, 9, 5))


def test_ac8_a_one_row_group_that_grew_gets_an_intake_then_a_count_the_same_day(
    tmp_path: Path,
) -> None:
    folder = export_copy(tmp_path)
    set_cell(folder, INVENTORY, "6", "Initial Quantity", "4")  # started 4, now 6

    batch = batches_of(planned(folder))["PHL003/001/P1"]

    assert (batch.intake.qty, batch.intake.day) == (4, date(2026, 9, 5))
    assert batch.count is not None
    assert (batch.count.qty, batch.count.day, batch.count.row) == (
        6, date(2026, 9, 5), 6,
    )  # fmt: skip


def test_ac8_a_row_typed_month_first_uses_the_mapping_date(plan: Plan) -> None:
    batch = batches_of(plan)["ALC002/001/P1"]

    assert batch.intake.day == date(2026, 9, 20)


def test_ac8_an_intake_of_zero_is_rejected_not_started(tmp_path: Path) -> None:
    folder = export_copy(tmp_path)
    set_cell(folder, INVENTORY, "1", "Updated Quantity", "0")  # first row: 0 -> 0

    plan = planned(folder)

    assert "PHL001/001/P2" not in batches_of(plan)
    rejected = plan.rejected[(INVENTORY, 1)]
    assert "no quantity to start with" in rejected.detail


# --------------------------------- the service rules the dry run runs (§4.2)


def test_a_blank_medium_with_no_default_is_rejected_with_words(
    tmp_path: Path,
) -> None:
    folder = export_copy(tmp_path)
    edit_mapping(folder, 'blank_media = "G001"', 'blank_media = ""')

    plan = planned(folder)

    rejected = plan.rejected[(INVENTORY, 6)]  # PHL003: the row with no medium
    assert "medium" in rejected.detail.lower()
    assert "PHL003/001/P1" not in batches_of(plan)


def test_a_medium_not_on_the_list_is_rejected_until_the_mapping_fixes_it(
    tmp_path: Path,
) -> None:
    folder = export_copy(tmp_path)
    set_cell(folder, INVENTORY, "1", "Media Current", "G999")  # PHL001, not listed

    assert (INVENTORY, 1) in planned(folder).rejected

    edit_mapping(folder, "[defaults]", '[media_fixes]\nG999 = "G001"\n\n[defaults]')
    fixed = planned(folder)

    assert (INVENTORY, 1) not in fixed.rejected
    assert batches_of(fixed)["PHL001/001/P2"].media == "G001"


def test_a_date_after_the_run_day_is_rejected_by_the_plan(
    tmp_path: Path,
) -> None:
    # The read refuses the future against its own clock; the plan checks the
    # database's day too, so a skewed clock cannot pass a dry run (§4.3).
    plan = make_plan(read_ok(export_copy(tmp_path)), date(2026, 9, 2))

    assert plan.rejected
    assert all(o.detail for o in plan.rejected.values())
    assert "PHL001/001/P2" not in batches_of(plan)  # its rows run to 15 Sep


def test_a_plant_in_an_inactive_genus_is_rejected_not_planned(
    tmp_path: Path,
) -> None:
    with as_system():
        staff = make_user("jade")
    with named_in_sql(staff, reason_code=NO_LONGER_USED):
        run("UPDATE genera SET active = false WHERE code = 'PHL'")

    plan = planned(export_copy(tmp_path))

    assert not [p for p in plan.plants if p.genus_code == "PHL"]
    assert any(file == PLANTS for file, _ in plan.rejected)
    assert not [k for k in batches_of(plan) if k.startswith("PHL")]


# ---------------------------------------------------------------- AC9


@pytest.mark.parametrize(("key", "qty", "v2_stage"), [
    ("ANT001/001/P0", 8, "P0"),
    ("WWS001/001/P1", 7, "P1"),
])  # fmt: skip
def test_ac9_a_seed_lot_is_one_intake_at_the_final_count_with_no_date_or_count(
    plan: Plan, key: str, qty: int, v2_stage: str
) -> None:
    batch = batches_of(plan)[key]

    assert (batch.unit, batch.container, batch.stage) == (
        "seed",
        "disposable_cup",
        "S0",
    )
    assert (batch.intake.qty, batch.intake.day) == (qty, None)
    assert batch.count is None
    assert v2_stage in batch.note  # V.2's own stage is kept in the note


# --------------------------------------------------------------- AC10


def test_ac10_the_intake_note_starts_with_the_repeat_key_and_gene(plan: Plan) -> None:
    for key, batch in batches_of(plan).items():
        assert batch.note.startswith(f"V2 {key} Pim"), batch.note


def test_ac10_middle_rows_contamination_and_former_batch_are_in_the_note(
    plan: Plan,
) -> None:
    batches = batches_of(plan)

    assert "2026-09-25 18" in batches["ALC002/001/P1"].note  # the middle row
    assert "5" in batches["ALC002/001/P1"].note  # contamination 2 + 3
    assert "001" in batches["PHL002/002/P2"].note  # Former Batch


def test_ac10_a_note_over_500_characters_is_rejected_never_cut(tmp_path: Path) -> None:
    folder = export_copy(tmp_path)
    set_cell(folder, INVENTORY, "5", "Former Batch", "x" * 600)

    plan = planned(folder)

    assert "PHL002/002/P2" not in batches_of(plan)
    assert "500 at most" in plan.rejected[(INVENTORY, 5)].detail


def test_the_plan_reads_the_database_and_writes_nothing(tmp_path: Path) -> None:
    from cucumber.core.tests.rows import fetch_one

    before = (
        fetch_one("SELECT count(*) FROM plants")[0],
        fetch_one("SELECT count(*) FROM events")[0],
    )

    planned(export_copy(tmp_path))

    assert (
        fetch_one("SELECT count(*) FROM plants")[0],
        fetch_one("SELECT count(*) FROM events")[0],
    ) == before


# ------------------------------------------------------------- G4 findings


@pytest.mark.parametrize(
    ("note", "key"),
    [
        ("V2 PHL001/001/P2 Pim; V.2 rows 1, 2", "PHL001/001/P2"),
        ("V2 PHL001/001/P2; V.2 rows 1, 2", "PHL001/001/P2"),  # no staff
        ("V2 PHL001/001/P2", "PHL001/001/P2"),
        ("V2 PGC002/001+002/P0 Pim Two; V.2 rows 16", "PGC002/001+002/P0"),
        ("V2 is what we called it", None),  # a staff note that starts alike
        ("PHL001/001/P2", None),
    ],
)
def test_g4_the_repeat_key_reads_back_from_the_note(note: str, key: str | None) -> None:
    assert repeat_key(note) == key


def test_g4_every_planned_note_reads_back_as_its_own_key(plan: Plan) -> None:
    assert {repeat_key(b.note) for b in plan.batches} == BATCH_KEYS
