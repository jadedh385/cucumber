"""U1.10a AC16 (design §4.4) and the report-path safety (§4.1).

The report is the Owner's proof, so its numbers, its header and its every-row
list are checked in the text; the file rules are checked on their own.
"""

import stat
from dataclasses import replace
from pathlib import Path

import pytest
from django.conf import settings

from cucumber.core.dates import bangkok_today
from cucumber.v2import.export import GenusRow, read_export
from cucumber.v2import.load import ImportRefused, Result, SkuTotal, run_import
from cucumber.v2import.report import (
    RunFacts,
    check_report_path,
    render,
    reserve_report,
    write_report,
)
from cucumber.v2import.tests.support import (
    HOYA_ROWS,
    INVENTORY_ROWS,
    PLANT_ROWS,
    TODAY,
    export_copy,
    import_admin,
    make_totals_differ,
    ready_database,
    set_cell,
)

pytestmark = pytest.mark.django_db(transaction=True)

FACTS = RunFacts(
    database="test_db",
    admin="importer@example.com",
    os_user="someone",
    host="the-mac",
    git_commit="abc1234",
    backup="backup-2026-11-20-0100",
    when="2026-11-20 09:00",
)


def report_for(folder: Path, *, commit: bool) -> tuple[str, Result]:
    admin = import_admin()
    result = run_import(folder, admin, bangkok_today(), commit=commit)
    return render(result, read_export(folder, TODAY), FACTS), result


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    ready_database()
    return export_copy(tmp_path)


# ------------------------------------------------------------ the header


def test_the_header_records_who_where_what_and_which_files(folder: Path) -> None:
    text, _ = report_for(folder, commit=False)

    export = read_export(folder, TODAY)
    for fact in ("test_db", "importer@example.com", "someone", "the-mac", "abc1234",
                 "backup-2026-11-20-0100"):  # fmt: skip
        assert fact in text
    assert all(digest in text for digest in export.hashes.values())


def test_a_dry_run_says_what_only_the_rehearsal_can_prove(folder: Path) -> None:
    dry, _ = report_for(folder, commit=False)

    assert "Dry run" in dry
    assert "proved only by the rehearsal" in dry


def test_a_real_run_is_labelled_real(folder: Path) -> None:
    text, _ = report_for(folder, commit=True)

    assert "Real run" in text
    assert "proved only by the rehearsal" not in text


# ------------------------------------------------------------------ AC16


def test_ac16_each_sku_shows_the_v2_total_and_the_cucumber_total(folder: Path) -> None:
    text, _ = report_for(folder, commit=True)

    row = next(line for line in text.splitlines() if line.startswith("| PHL002 "))
    assert "24" in row and row.count("24") >= 2  # V.2 and Cucumber agree


def test_ac16_the_totals_line_is_there_and_the_run_matches(folder: Path) -> None:
    text, result = report_for(folder, commit=True)

    assert result.matches
    assert "Totals" in text


def test_ac16_an_unexplained_difference_is_shown_and_the_result_does_not_match(
    folder: Path,
) -> None:
    _, result = report_for(folder, commit=False)
    wrong = replace(
        result, committed=True, totals=(*result.totals, SkuTotal("PHL001", 10, 9))
    )

    text = render(wrong, read_export(folder, TODAY), FACTS)

    assert not wrong.matches
    assert "PHL001" in text and "difference" in text.lower()


def test_ac16_every_row_has_its_outcome_listed_by_file_and_number(folder: Path) -> None:
    text, _ = report_for(folder, commit=False)

    assert text.count("| Inventory |") == INVENTORY_ROWS
    assert text.count("| product_plants |") == PLANT_ROWS
    assert text.count("| consolidated_hoya_list |") == HOYA_ROWS


def test_ac16_the_lists_name_renames_merges_skips_and_added_genera(
    folder: Path,
) -> None:
    text, _ = report_for(folder, commit=False)

    for heading in ("Renamed", "Merged", "Skipped", "Genera added"):
        assert heading in text
    assert "Obliqua" in text  # a rename
    assert "PHL005" in text  # a merged row
    assert "ALC001" in text  # a skipped zero group
    assert "Welwitschia" in text  # a genus added


def test_the_report_escapes_pipes_and_backticks_in_a_name(
    folder: Path,
) -> None:
    set_cell(folder, "product_plants.csv", "PHL002", "Cultivar", "Ver|ru`cosum")

    text, _ = report_for(folder, commit=False)

    assert "Ver\\|ru\\`cosum" in text  # the one table row stays one cell


def test_the_report_turns_a_line_break_into_a_space(folder: Path) -> None:
    # A name cannot hold one (the read refuses control characters), so the
    # free-text header facts prove the rule.
    result = run_import(folder, import_admin(), bangkok_today(), commit=False)
    facts = replace(FACTS, host="the\nmac", os_user="some\r\none")

    text = render(result, read_export(folder, TODAY), facts)

    assert "the mac" in text
    assert "the\nmac" not in text
    assert "\r" not in text


# ------------------------------------------------------- where it is written


def test_a_report_path_outside_the_repo_that_does_not_exist_is_accepted(
    tmp_path: Path,
) -> None:
    path = tmp_path / "v2-import-report-2026-11-20.md"

    assert check_report_path(path, Path(settings.BASE_DIR)) == path.resolve()


def test_a_report_path_inside_the_repo_is_refused() -> None:
    inside = Path(settings.BASE_DIR) / "v2-import-report-2026-11-20.md"

    with pytest.raises(ImportRefused) as caught:
        check_report_path(inside, Path(settings.BASE_DIR))

    assert "not inside the repo" in str(caught.value)


def test_a_report_path_that_resolves_into_the_repo_through_a_link_is_refused(
    tmp_path: Path,
) -> None:
    link = tmp_path / "out"
    link.symlink_to(Path(settings.BASE_DIR))

    with pytest.raises(ImportRefused):
        check_report_path(link / "r.md", Path(settings.BASE_DIR))


def test_an_existing_report_file_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "r.md"
    path.write_text("signed")

    with pytest.raises(ImportRefused) as caught:
        check_report_path(path, Path(settings.BASE_DIR))

    assert "file must not exist" in str(caught.value)


def test_a_report_is_never_overwritten(tmp_path: Path) -> None:
    path = tmp_path / "r.md"
    reserve_report(path)
    write_report(path, "first")

    with pytest.raises(ImportRefused):
        reserve_report(path)  # the file is made exclusively, before the load

    assert path.read_text() == "first"


def test_g4_a_reserved_report_is_private_and_a_missing_folder_is_refused(
    tmp_path: Path,
) -> None:
    path = tmp_path / "r.md"

    reserve_report(path)

    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    with pytest.raises(ImportRefused, match="--report"):
        reserve_report(tmp_path / "missing" / "r.md")


def test_g4_a_refused_commit_is_not_called_a_dry_run(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_totals_differ(monkeypatch)
    admin = import_admin()
    result = run_import(folder, admin, bangkok_today(), commit=True)

    text = render(result, read_export(folder, TODAY), FACTS)

    assert result.committed is False
    assert "Real run: refused, nothing written" in text
    assert "Dry run" not in text


def test_g4_markdown_characters_in_a_name_are_escaped(folder: Path) -> None:
    _, result = report_for(folder, commit=False)
    export = read_export(folder, TODAY)
    plan = replace(
        result.plan,
        genera_to_add=(GenusRow("ZZZ", "<b>x</b> [a](http://x) ![i] & !"),),
    )

    text = render(replace(result, plan=plan), export, FACTS)

    line = next(ln for ln in text.splitlines() if "ZZZ" in ln)
    for raw in "<>&[]!":
        assert f"\\{raw}" in line
        assert f" {raw}" not in line.replace(f"\\{raw}", "")
