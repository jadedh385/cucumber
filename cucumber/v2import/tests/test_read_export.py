"""U1.10a AC1 (design §4.1, §6): read the export, refuse what cannot be read.

No database: `read_export` only reads files. One test per refusal, each
breaking one cell of the made-up export; all errors come back together.
"""

from pathlib import Path

import pytest

from cucumber.v2import import export as export_module
from cucumber.v2import.export import ExportRefused, read_export
from cucumber.v2import.tests.support import (
    GENERA,
    HOYA,
    HOYA_ROWS,
    INVENTORY,
    INVENTORY_ROWS,
    PLANT_ROWS,
    PLANTS,
    TODAY,
    append_row,
    drop_column,
    edit_mapping,
    errors_of,
    export_copy,
    read_ok,
    set_cell,
)


def words_for(
    errors: list[tuple[str, int | None, str | None, str]],
    where: tuple[str, int | None, str | None],
) -> str:
    """The words of the one error at (file, row, column), or fail."""
    hits = [e[3] for e in errors if e[:3] == where]
    assert hits, f"no error at {where}; got {errors}"
    return hits[0]


# ------------------------------------------------------------- a clean read


def test_a_clean_export_is_read_whole(tmp_path: Path) -> None:
    folder = export_copy(tmp_path)

    export = read_ok(folder)

    assert len(export.inventory) == INVENTORY_ROWS
    assert len(export.plants) == PLANT_ROWS
    assert len(export.hoya) == HOYA_ROWS
    assert {g.code for g in export.genera} >= {"PHL", "MON", "WWS"}
    assert export.inventory[0].updated_date.isoformat() == "2026-09-01"


def test_dates_are_read_day_first_and_the_mapping_fix_wins(tmp_path: Path) -> None:
    export = read_ok(export_copy(tmp_path))

    by_no = {row.no: row for row in export.inventory}
    assert by_no[2].updated_date.isoformat() == "2026-09-15"  # 15/9/2026
    assert by_no[9].updated_date.isoformat() == "2026-09-20"  # "9/20/2026", fixed


def test_every_file_gets_a_sha256_for_the_report_header(tmp_path: Path) -> None:
    export = read_ok(export_copy(tmp_path))

    assert set(export.hashes) == {INVENTORY, PLANTS, GENERA, HOYA, "mapping.toml"}
    assert all(len(h) == 64 for h in export.hashes.values())


def test_the_blank_first_line_and_the_unused_columns_are_not_read(
    tmp_path: Path,
) -> None:
    # Row 1 has "=Stage: …" pasted in column 21: it is not a read column.
    assert read_ok(export_copy(tmp_path)).inventory[0].no == 1


def test_a_trailing_space_in_a_genus_name_is_tidied(tmp_path: Path) -> None:
    export = read_ok(export_copy(tmp_path))

    assert {g.code: g.name for g in export.genera}["WWS"] == "Welwitschia"


# -------------------------------------------------- the refusals (§6 words)


def test_ac1_a_missing_column_is_named(tmp_path: Path) -> None:
    folder = export_copy(tmp_path)
    drop_column(folder, INVENTORY, "Updated Date")

    errors = errors_of(folder)

    assert 'no column "Updated Date"' in words_for(
        errors, (INVENTORY, None, "Updated Date")
    )


def test_ac1_an_unknown_stage_is_refused_with_its_row(tmp_path: Path) -> None:
    folder = export_copy(tmp_path)
    set_cell(folder, INVENTORY, "12", "Stage", "P3")

    errors = errors_of(folder)

    assert "is not P0, P1 or P2" in words_for(errors, (INVENTORY, 12, "Stage"))


def test_ac1_an_inventory_sku_not_in_product_plants_is_refused(tmp_path: Path) -> None:
    folder = export_copy(tmp_path)
    set_cell(folder, INVENTORY, "12", "SKU", "XYZ001")

    errors = errors_of(folder)

    assert "is not in product_plants" in words_for(errors, (INVENTORY, 12, "SKU"))


def test_ac1_a_duplicate_plant_sku_is_refused_naming_the_first_row(
    tmp_path: Path,
) -> None:
    folder = export_copy(tmp_path)
    append_row(folder, PLANTS, ["PHL001", "Philodendron", "Again", "", ""])

    errors = errors_of(folder)

    words = words_for(errors, (PLANTS, PLANT_ROWS + 1, "SKU"))
    assert "is also on row 1" in words


def test_ac1_a_duplicate_hoya_sku_is_refused(tmp_path: Path) -> None:
    folder = export_copy(tmp_path)
    append_row(folder, HOYA, ["HYA001", "Hoya Again"])

    errors = errors_of(folder)

    assert "is also on row 1" in words_for(errors, (HOYA, HOYA_ROWS + 1, "SKU"))


def test_ac1_a_date_in_neither_order_is_refused_unless_the_mapping_fixes_it(
    tmp_path: Path,
) -> None:
    folder = export_copy(tmp_path)
    edit_mapping(folder, '9 = "2026-09-20"', "")  # row 9 is typed 9/20/2026

    errors = errors_of(folder)

    words = words_for(errors, (INVENTORY, 9, "Updated Date"))
    assert "is not d/m/y and has no fix in mapping.toml" in words


@pytest.mark.parametrize("bad", ["5.5", "-1", "five", "1e3"])
def test_ac1_a_count_that_is_not_a_whole_number_or_is_negative_is_refused(
    tmp_path: Path, bad: str
) -> None:
    folder = export_copy(tmp_path)
    set_cell(folder, INVENTORY, "12", "Updated Quantity", bad)

    errors = errors_of(folder)

    assert "is not a whole number" in words_for(
        errors, (INVENTORY, 12, "Updated Quantity")
    )


@pytest.mark.parametrize("bad", ["PH1", "PHL", "001PHL", "PHL 001"])
def test_ac1_a_sku_that_is_not_three_letters_and_digits_is_refused(
    tmp_path: Path, bad: str
) -> None:
    folder = export_copy(tmp_path)
    set_cell(folder, PLANTS, "PHL004", "SKU", bad)

    assert any(e[0] == PLANTS and e[2] == "SKU" for e in errors_of(folder))


def test_ac1_a_sku_whose_genus_code_is_not_in_the_genus_list_is_refused(
    tmp_path: Path,
) -> None:
    folder = export_copy(tmp_path)
    append_row(folder, PLANTS, ["ZZZ001", "Zedia", "Lonely", "", ""])

    assert any(e[0] == PLANTS and e[2] == "SKU" for e in errors_of(folder))


def test_ac1_a_hidden_character_in_any_read_cell_is_refused(tmp_path: Path) -> None:
    folder = export_copy(tmp_path)
    set_cell(folder, INVENTORY, "12", "Staff", "Ge​ne")  # zero-width space

    assert any(e[:3] == (INVENTORY, 12, "Staff") for e in errors_of(folder))


@pytest.mark.parametrize("lead", ["=", "+", "@"])
def test_ac1_a_cell_that_starts_like_a_formula_is_refused(
    tmp_path: Path, lead: str
) -> None:
    folder = export_copy(tmp_path)
    set_cell(folder, INVENTORY, "12", "Media Current", f"{lead}SUM(A1)")

    errors = errors_of(folder)

    assert "starts with a formula character" in words_for(
        errors, (INVENTORY, 12, "Media Current")
    )


def test_ac1_a_date_after_the_bangkok_today_is_refused(tmp_path: Path) -> None:
    folder = export_copy(tmp_path)
    set_cell(folder, INVENTORY, "12", "Updated Date", "1/2/2027")

    errors = errors_of(folder)

    assert "is in the future" in words_for(errors, (INVENTORY, 12, "Updated Date"))


def test_ac1_a_date_before_the_earliest_v2_day_is_refused(tmp_path: Path) -> None:
    folder = export_copy(tmp_path)
    set_cell(folder, INVENTORY, "12", "Updated Date", "8/10/2016")  # a typo year

    assert any(e[:3] == (INVENTORY, 12, "Updated Date") for e in errors_of(folder))


def test_ac1_the_mapping_must_say_the_earliest_date(tmp_path: Path) -> None:
    folder = export_copy(tmp_path)
    edit_mapping(folder, 'earliest_date = "2026-08-01"', "")

    with pytest.raises(ExportRefused):
        read_export(folder, TODAY)


def test_ac1_a_file_over_the_size_limit_is_refused_before_parsing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(export_module, "MAX_FILE_BYTES", 100)

    assert any(e[0] == INVENTORY for e in errors_of(export_copy(tmp_path)))


def test_ac1_a_file_with_too_many_rows_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(export_module, "MAX_ROWS", 5)

    errors = errors_of(export_copy(tmp_path))

    assert "Inventory: over 5 rows" in words_for(errors, (INVENTORY, None, None))


def test_ac1_a_missing_file_is_refused(tmp_path: Path) -> None:
    folder = export_copy(tmp_path)
    (folder / GENERA).unlink()

    assert any(e[0] == GENERA for e in errors_of(folder))


def test_s_a_symlink_inside_the_export_folder_is_refused(tmp_path: Path) -> None:
    folder = export_copy(tmp_path)
    real = tmp_path / "elsewhere.csv"
    real.write_text((folder / GENERA).read_text())
    (folder / GENERA).unlink()
    (folder / GENERA).symlink_to(real)

    assert any(e[0] == GENERA for e in errors_of(folder))


def test_ac1_every_error_is_reported_together_not_just_the_first(
    tmp_path: Path,
) -> None:
    folder = export_copy(tmp_path)
    set_cell(folder, INVENTORY, "12", "Stage", "P3")
    set_cell(folder, INVENTORY, "13", "Updated Quantity", "5.5")
    append_row(folder, PLANTS, ["PHL001", "Philodendron", "Again", "", ""])

    errors = errors_of(folder)

    assert {(e[0], e[1]) for e in errors} >= {
        (INVENTORY, 12),
        (INVENTORY, 13),
        (PLANTS, PLANT_ROWS + 1),
    }
