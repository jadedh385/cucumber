"""U1.10a design §5, §6: `manage.py import_v2`, argument by argument.

The command only parses, checks who and where, and calls `v2import`. Exit
code: a `CommandError` (non-zero) for any refusal or any unexplained
difference (AC16); nothing is written on a dry run (AC11).
"""

import hashlib
import stat
from dataclasses import replace
from datetime import date
from io import StringIO
from pathlib import Path

import pytest
from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError

from cucumber.core.dates import bangkok_today
from cucumber.core.tests.stock import make_staff
from cucumber.v2import import load as load_module
from cucumber.v2import.load import Result
from cucumber.v2import.management.commands import import_v2 as import_module
from cucumber.v2import.tests.support import (
    INVENTORY,
    LOADED_BATCHES,
    count_of,
    export_copy,
    make_totals_differ,
    ready_database,
    set_cell,
)

pytestmark = pytest.mark.django_db(transaction=True)

BACKUP = "backup-2026-11-20-0100"


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    ready_database()
    make_staff("importer", "admin")
    return export_copy(tmp_path)


def run_command(
    folder: Path, report: Path, *extra: str, admin: str = "importer@example.com"
) -> str:
    out = StringIO()
    call_command(
        "import_v2", "--export", str(folder), "--as", admin, "--report", str(report),
        *extra, stdout=out,
    )  # fmt: skip
    return out.getvalue()


def test_a_dry_run_is_the_default_writes_the_report_and_changes_nothing(
    folder: Path, tmp_path: Path
) -> None:
    report = tmp_path / "out" / "r.md"
    report.parent.mkdir()

    summary = run_command(folder, report)

    assert report.exists() and "Dry run" in report.read_text()
    assert count_of("batches") == 0 and count_of("plants") == 0
    assert summary.strip()  # a short summary on stdout


def test_commit_with_a_backup_name_loads_and_records_the_backup(
    folder: Path, tmp_path: Path
) -> None:
    report = tmp_path / "r.md"

    run_command(folder, report, "--commit", "--backup", BACKUP)

    assert count_of("batches") == LOADED_BATCHES
    assert BACKUP in report.read_text()


def test_commit_without_a_backup_name_is_refused_and_writes_nothing(
    folder: Path, tmp_path: Path
) -> None:
    with pytest.raises(CommandError, match="--backup"):
        run_command(folder, tmp_path / "r.md", "--commit")

    assert count_of("plants") == 0


def test_commit_is_refused_while_the_app_is_connected_and_busy(
    folder: Path, tmp_path: Path, app_db: object
) -> None:
    with app_db.transaction():  # type: ignore[attr-defined]
        app_db.execute("SELECT 1")  # type: ignore[attr-defined]
        with pytest.raises(CommandError, match="Stop the app first"):
            run_command(folder, tmp_path / "r.md", "--commit", "--backup", BACKUP)

    assert count_of("plants") == 0


def test_a_name_that_is_not_an_admin_is_refused_before_anything_is_read(
    folder: Path, tmp_path: Path
) -> None:
    make_staff("just_a_tech", "tech")
    missing = tmp_path / "does-not-exist"  # would fail first if it were read

    with pytest.raises(CommandError, match="not an active Admin"):
        run_command(missing, tmp_path / "r.md", admin="just_a_tech@example.com")


def test_a_report_path_inside_the_repo_is_refused(folder: Path) -> None:
    inside = Path(settings.BASE_DIR) / "v2-import-report-test.md"

    with pytest.raises(CommandError, match="not inside the repo"):
        run_command(folder, inside)

    assert not inside.exists()


def test_an_existing_report_file_is_refused_and_left_alone(
    folder: Path, tmp_path: Path
) -> None:
    report = tmp_path / "r.md"
    report.write_text("signed")

    with pytest.raises(CommandError, match="must not exist"):
        run_command(folder, report)

    assert report.read_text() == "signed"


def test_an_unreadable_export_stops_with_every_error_listed(
    folder: Path, tmp_path: Path
) -> None:
    set_cell(folder, INVENTORY, "12", "Stage", "P3")
    set_cell(folder, INVENTORY, "13", "Updated Quantity", "5.5")

    with pytest.raises(CommandError) as caught:
        run_command(folder, tmp_path / "r.md", "--commit", "--backup", BACKUP)

    assert "row 12" in str(caught.value) and "row 13" in str(caught.value)
    assert count_of("plants") == 0


def test_a_plan_with_a_rejected_row_exits_non_zero_and_writes_nothing(
    folder: Path, tmp_path: Path
) -> None:
    (folder / "mapping.toml").write_text(
        (folder / "mapping.toml").read_text().replace('MON002 = "Obliqua"', "")
    )

    with pytest.raises(CommandError):
        run_command(folder, tmp_path / "r.md", "--commit", "--backup", BACKUP)

    assert count_of("plants") == 0


def test_ac16_a_forced_mismatch_exits_non_zero(
    folder: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = load_module.run_import

    def mismatched(*args: object, **kwargs: object) -> Result:
        result = real(*args, **kwargs)  # type: ignore[arg-type]
        bad = load_module.SkuTotal("PHL001", 10, 9)
        return replace(result, totals=(*result.totals, bad))

    monkeypatch.setattr(
        "cucumber.v2import.management.commands.import_v2.run_import", mismatched
    )

    with pytest.raises(CommandError):
        run_command(folder, tmp_path / "r.md")


# ------------------------------------------------------------- G4 findings


def test_g4_a_report_folder_that_is_missing_stops_a_commit_before_it_writes(
    folder: Path, tmp_path: Path
) -> None:
    with pytest.raises(CommandError, match="--report"):
        run_command(
            folder, tmp_path / "no-such-folder" / "r.md", "--commit", "--backup", BACKUP
        )

    assert count_of("plants") == 0


def test_g4_the_report_file_is_private(folder: Path, tmp_path: Path) -> None:
    report = tmp_path / "r.md"

    run_command(folder, report)

    assert stat.S_IMODE(report.stat().st_mode) == 0o600


def test_g4_a_refused_run_leaves_no_empty_report_behind(
    folder: Path, tmp_path: Path
) -> None:
    set_cell(folder, INVENTORY, "12", "Stage", "P3")
    report = tmp_path / "r.md"

    with pytest.raises(CommandError):
        run_command(folder, report)

    assert not report.exists()  # or the Owner could not run again to the same name


def test_g4_the_report_describes_the_files_that_were_loaded_not_a_second_read(
    folder: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = load_module.run_import
    report = tmp_path / "r.md"
    original = hashlib.sha256((folder / INVENTORY).read_bytes()).hexdigest()

    def then_the_file_changes(*args: object, **kwargs: object) -> Result:
        result = real(*args, **kwargs)  # type: ignore[arg-type]
        set_cell(folder, INVENTORY, "12", "Updated Quantity", "99")
        return result

    monkeypatch.setattr(
        "cucumber.v2import.management.commands.import_v2.run_import",
        then_the_file_changes,
    )

    run_command(folder, report, "--commit", "--backup", BACKUP)

    assert original in report.read_text()


def test_g4_the_run_date_is_read_once(
    folder: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[int] = []

    def counted() -> date:
        calls.append(1)
        return bangkok_today()

    monkeypatch.setattr(
        "cucumber.v2import.management.commands.import_v2.bangkok_today", counted
    )

    run_command(folder, tmp_path / "r.md")

    assert len(calls) == 1  # a midnight between two reads cannot split the run


def test_g4_a_report_that_cannot_be_written_after_the_commit_is_printed(
    folder: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full_disk(path: Path, text: str) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(import_module, "write_report", full_disk)

    summary = run_command(folder, tmp_path / "r.md", "--commit", "--backup", BACKUP)

    assert count_of("batches") == LOADED_BATCHES  # the load stands
    assert "# V.2 import report" in summary and "SHA-256" in summary


def test_g4_a_refused_commit_says_so_in_the_report_and_the_summary(
    folder: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_totals_differ(monkeypatch)
    report = tmp_path / "r.md"
    out = StringIO()

    with pytest.raises(CommandError):
        call_command(
            "import_v2", "--export", str(folder), "--as", "importer@example.com",
            "--report", str(report), "--commit", "--backup", BACKUP, stdout=out,
        )  # fmt: skip

    text = report.read_text()
    assert "Real run: refused, nothing written" in text
    assert "Dry run" not in text
    assert "Real run: refused, nothing written" in out.getvalue()
    assert count_of("batches") == 0


def test_g4_a_dry_run_is_still_called_a_dry_run(folder: Path, tmp_path: Path) -> None:
    report = tmp_path / "r.md"

    run_command(folder, report)

    assert "Dry run" in report.read_text()
