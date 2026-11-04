"""U0.11 Q3 c: after a good production deploy its copy goes off the Mac too
(design §4.2); a failed upload never fails the deploy. And a failed deploy
says to restore with `scripts.restore` (design §7).
"""

from pathlib import Path

from scripts.backup_steps import AGE_HEADER
from scripts.tests.fake_server import NEW, R2_URL, FakeServer, rollback_line
from scripts.tests.test_deploy import deploy

BACKUP_NAME = f"2026-10-13-1405-before-{NEW}.dump"
COUNTS_NAME = f"2026-10-13-1405-before-{NEW}.counts.json"


def test_a_good_production_deploy_uploads_its_copy_and_counts(tmp_path: Path) -> None:
    server = FakeServer()

    code, place = deploy(tmp_path, server, environment="production")

    assert code == 0, server.output()
    assert [upload.url for upload in server.uploads] == [
        f"{R2_URL}/daily/cucumber-production-{COUNTS_NAME}.age",
        f"{R2_URL}/daily/cucumber-production-{BACKUP_NAME}.age",
    ]
    assert all(upload.data.startswith(AGE_HEADER) for upload in server.uploads)
    assert (place.backups / BACKUP_NAME).is_file(), "the local copy stays"
    assert list(place.backups.glob("*.age")) == []


def test_the_upload_comes_after_the_new_version_answers(tmp_path: Path) -> None:
    server = FakeServer()

    deploy(tmp_path, server, environment="production")

    kinds = server.kinds()
    last_health = len(kinds) - 1 - kinds[::-1].index("health")
    assert server.index("upload") > last_health


def test_the_deploys_copy_is_counted_in_a_scratch_restore(tmp_path: Path) -> None:
    server = FakeServer()

    _, place = deploy(tmp_path, server, environment="production")

    assert server.first("scratch-restore").stdin == place.backups / BACKUP_NAME
    assert len(server.all("backup")) == 1, "the deploy's own dump, not a second"


def test_a_failed_upload_is_a_note_and_an_alert_not_a_failed_deploy(
    tmp_path: Path,
) -> None:
    server = FakeServer(failing={"upload"})

    code, place = deploy(tmp_path, server, environment="production")

    assert code == 0, server.output()
    assert place.current.read_text().strip() == NEW
    assert any(line.startswith("Done: production now runs") for line in server.said)
    assert any(line.startswith("Note:") and "upload" in line for line in server.said), (
        server.output()
    )
    assert len(server.all("alert")) == 1
    assert "heartbeat" not in server.kinds()


def test_a_staging_deploy_uploads_nothing(tmp_path: Path) -> None:
    server = FakeServer()

    code, _ = deploy(tmp_path, server)

    assert code == 0
    assert not {"encrypt", "upload", "heartbeat"} & set(server.kinds())


def test_a_failed_deploy_uploads_nothing(tmp_path: Path) -> None:
    server = FakeServer(failing={"migrate"})

    code, _ = deploy(tmp_path, server, environment="production")

    assert code == 1
    assert server.uploads == []


def test_a_failed_production_deploy_says_how_to_restore_with_the_command(
    tmp_path: Path,
) -> None:
    server = FakeServer(
        failing={"migrate"},
        pending_outputs=[
            '{"pending": ["core.0099_x"], "unknown": []}',
            '{"pending": [], "unknown": []}',
        ],
    )

    deploy(tmp_path, server, environment="production")

    assert rollback_line("production", BACKUP_NAME) in server.said
