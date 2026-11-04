"""AC3, AC12, AC14: the timer, the restore runbook and the secrets template
(U0.11 design §4.1, §8, §9).
"""

import plistlib
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.backup import BACKUP_SECRETS

ROOT = Path(__file__).resolve().parents[2]
PLIST = ROOT / "deploy" / "com.southeastcanopy.cucumber-backup.plist.example"
RUNBOOK = ROOT / "docs" / "runbooks" / "restore.md"
RELEASE = ROOT / "docs" / "runbooks" / "release.md"
SECRETS_EXAMPLE = ROOT / "deploy" / "secrets.env.example"


# ------------------------------------------------------------ the timer
def timer() -> dict[str, object]:
    with PLIST.open("rb") as file:
        agent = plistlib.load(file)
    assert isinstance(agent, dict)
    return agent


def test_the_timer_runs_the_backup_for_production_at_two() -> None:
    agent = timer()

    assert agent["Label"] == "com.southeastcanopy.cucumber-backup"
    assert agent["StartCalendarInterval"] == {"Hour": 2, "Minute": 0}
    arguments = agent["ProgramArguments"]
    assert isinstance(arguments, list)
    assert arguments[-3:] == ["-m", "scripts.backup", "production"]
    assert "--no-dev" in arguments


def test_the_timer_does_not_run_when_loaded() -> None:
    assert timer().get("RunAtLoad", False) is False


def test_the_timer_writes_to_the_backup_log() -> None:
    agent = timer()

    for key in ("StandardOutPath", "StandardErrorPath"):
        path = agent[key]
        assert isinstance(path, str)
        assert path.endswith("/cucumber/production/logs/backup.log"), path
    working = agent["WorkingDirectory"]
    assert isinstance(working, str)
    assert working.endswith("/cucumber/production/src"), working


@pytest.mark.skipif(sys.platform != "darwin", reason="plutil is macOS only")
def test_the_timer_passes_plutil() -> None:
    subprocess.run(["plutil", "-lint", str(PLIST)], check=True, capture_output=True)


# ------------------------------------------------------ the secrets template
@pytest.mark.parametrize("name", BACKUP_SECRETS)
def test_each_backup_value_is_in_the_secrets_template(name: str) -> None:
    assert f"\n{name}=" in SECRETS_EXAMPLE.read_text()


def test_the_template_never_holds_a_private_age_key() -> None:
    assert "AGE-SECRET-KEY" not in SECRETS_EXAMPLE.read_text()


# --------------------------------------------------------- the runbook (AC12)
@pytest.mark.parametrize(
    "heading",
    [
        "## What you need before anything",
        "## Find the copy",
        "## Restore onto staging (the drill)",
        "## Restore onto the fallback cloud server",
        "## Roll back a deploy",
        "## After a restore",
        "## Files",
        "## If the key is lost",
    ],
)
def test_the_runbook_has_each_part_of_design_8(heading: str) -> None:
    assert heading in RUNBOOK.read_text().splitlines()


def test_the_runbook_restores_with_the_one_command() -> None:
    text = RUNBOOK.read_text()

    assert "python -m scripts.restore" in text
    assert "Restore checked:" in text, "says what a good check prints"


def test_the_runbook_says_where_files_go_when_photos_arrive() -> None:
    """AC14, Q9 a: database only now; one line for Phase 3."""
    section = RUNBOOK.read_text().split("## Files", 1)[1].split("\n## ", 1)[0]

    assert "Phase 3" in section


def test_release_md_links_to_the_runbook_instead_of_its_own_steps() -> None:
    text = RELEASE.read_text()

    assert "## Restore a copy (production)" in text, "older notes link here"
    assert "restore.md" in text
    assert "Until U0.11 writes the full restore runbook" not in text
    assert "DROP DATABASE cucumber WITH (FORCE)" not in text, "one path, not two"
