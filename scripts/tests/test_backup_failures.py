"""AC2, AC6, AC7: a failed step stops the run, leaves nothing half done, and
tells the Owner on Discord; only a good upload pings the heartbeat (U0.11
design §3, §5, §9).
"""

import json
from pathlib import Path

import pytest

import scripts.backup
from scripts.tests.fake_server import (
    DISCORD_WEBHOOK,
    HEARTBEAT_URL,
    NEW,
    R2_KEY_ID,
    R2_SECRET,
    FakeServer,
)
from scripts.tests.test_backup import COPY, LAST_NIGHT, back_up

# A command kind failing -> the step the alert names.
STEPS = [
    ("backup", "dump"),
    ("backup-check", "read check"),
    ("scratch-create", "counts"),
    ("scratch-restore", "counts"),
    ("counts", "counts"),
    ("encrypt", "encrypt"),
    ("upload", "upload"),
]


def alert_texts(server: FakeServer) -> list[str]:
    """The `content` of each Discord message the run tried to send."""
    texts = []
    for call in server.all("alert"):
        for word in call.command:
            if word.startswith("{"):
                texts.append(json.loads(word)["content"])
    return texts


def assert_no_secret_shown(server: FakeServer) -> None:
    """A failed `curl` error holds its whole command line; the log and the
    Discord text must still not show a webhook, heartbeat URL or key."""
    shown = server.output() + "".join(alert_texts(server))
    for secret in (DISCORD_WEBHOOK, HEARTBEAT_URL, R2_SECRET, R2_KEY_ID):
        assert secret not in shown, secret


@pytest.mark.parametrize(("kind", "step"), STEPS)
def test_a_failed_step_stops_the_run_and_alerts_with_its_name(
    tmp_path: Path, kind: str, step: str
) -> None:
    server = FakeServer(failing={kind})

    code, _ = back_up(tmp_path, server)

    assert code == 1
    texts = alert_texts(server)
    assert len(texts) == 1, server.kinds()
    assert texts[0].startswith(f"Backup failed at {step} on production: "), texts[0]
    assert f"pretend {kind} error" in texts[0]
    assert_no_secret_shown(server)


@pytest.mark.parametrize(("kind", "step"), STEPS)
def test_a_failed_run_uploads_nothing_and_does_not_ping_the_heartbeat(
    tmp_path: Path, kind: str, step: str
) -> None:
    server = FakeServer(failing={kind})

    back_up(tmp_path, server)

    assert server.uploads == []
    assert "heartbeat" not in server.kinds()


@pytest.mark.parametrize(("kind", "step"), STEPS)
def test_a_failed_run_leaves_no_encrypted_file_and_keeps_last_nights_copy(
    tmp_path: Path, kind: str, step: str
) -> None:
    server = FakeServer(failing={kind})

    _, place = back_up(tmp_path, server)

    assert list(place.backups.glob("*.age")) == []
    assert list(place.backups.glob("*.counts.json")) == []
    assert (place.backups / LAST_NIGHT).is_file(), "a failed run deletes no good copy"


@pytest.mark.parametrize("kind", ["backup", "backup-check"])
def test_a_copy_that_was_cut_off_or_does_not_read_is_not_kept(
    tmp_path: Path, kind: str
) -> None:
    server = FakeServer(failing={kind})

    _, place = back_up(tmp_path, server)

    assert not (place.backups / COPY).exists()


def test_a_listing_without_table_data_fails_the_read_check(tmp_path: Path) -> None:
    server = FakeServer(listing="; Archive created at 2026-11-05 02:00:00\n")

    code, place = back_up(tmp_path, server)

    assert code == 1
    assert alert_texts(server)[0].startswith(
        "Backup failed at read check on production"
    )
    assert not (place.backups / COPY).exists()
    assert "upload" not in server.kinds()


@pytest.mark.parametrize("kind", ["scratch-restore", "counts"])
def test_the_scratch_database_is_dropped_even_when_counting_fails(
    tmp_path: Path, kind: str
) -> None:
    server = FakeServer(failing={kind})

    back_up(tmp_path, server)

    kinds = server.kinds()
    assert "scratch-drop" in kinds[kinds.index(kind) :]


def test_a_failed_upload_of_the_copy_after_its_counts_still_fails(
    tmp_path: Path,
) -> None:
    """The bucket keeps whole objects only; a counts file without its copy is
    harmless, and the run still alerts and skips the heartbeat."""
    server = FakeServer()
    real_run = server.run
    sent = 0

    def second_upload_fails(command, env=None, *, stdin=None, stdout=None):  # type: ignore[no-untyped-def]
        nonlocal sent
        if "--upload-file" in command:
            sent += 1
            if sent == 2:
                raise RuntimeError("`curl` failed: (56) Recv failure")
        return real_run(command, env, stdin=stdin, stdout=stdout)

    server.run = second_upload_fails  # type: ignore[method-assign]

    code, _ = back_up(tmp_path, server)

    assert code == 1
    assert alert_texts(server)[0].startswith("Backup failed at upload on production")
    assert "heartbeat" not in server.kinds()


# --------------------------------------------------------- the alerts fail
def test_an_alert_that_fails_is_logged_and_the_first_error_still_shows(
    tmp_path: Path,
) -> None:
    server = FakeServer(failing={"backup", "alert"})

    code, _ = back_up(tmp_path, server)

    assert code == 1
    assert "pretend backup error" in server.output()
    assert "pretend alert error" in server.output()
    assert_no_secret_shown(server)


def test_a_failed_heartbeat_is_logged_but_the_copy_counts_as_made(
    tmp_path: Path,
) -> None:
    """The copy is in the bucket; if pings keep failing, the outside monitor
    emails the Owner after 26 hours (design §5)."""
    server = FakeServer(failing={"heartbeat"})

    code, _ = back_up(tmp_path, server)

    assert code == 0
    assert "pretend heartbeat error" in server.output()
    assert_no_secret_shown(server)
    assert "alert" not in server.kinds()


def test_the_version_comes_from_what_runs_now(tmp_path: Path) -> None:
    server = FakeServer()

    back_up(tmp_path, server)

    assert all(NEW in upload.name for upload in server.uploads)


@pytest.mark.parametrize("kind", ["scratch-restore", "encrypt", "upload"])
def test_a_copy_that_was_not_sent_is_not_kept(tmp_path: Path, kind: str) -> None:
    """Else tomorrow's run sees it as this month's copy and skips the monthly."""
    server = FakeServer(failing={kind})

    _, place = back_up(tmp_path, server)

    assert not (place.backups / COPY).exists()
    assert (place.backups / LAST_NIGHT).is_file()


def test_a_backups_folder_that_cannot_be_made_alerts_with_a_step_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(folder: Path) -> None:
        raise PermissionError("denied")

    monkeypatch.setattr(scripts.backup, "private_folder", refuse)
    server = FakeServer()

    code, _ = back_up(tmp_path, server)

    assert code == 1
    assert any("dump" in text for text in alert_texts(server))


def test_a_tidy_that_fails_after_a_good_upload_still_counts_as_made(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(place: object, copy: Path) -> None:
        raise PermissionError("denied")

    monkeypatch.setattr(scripts.backup, "replace_old_nightly", refuse)
    server = FakeServer()

    code, _ = back_up(tmp_path, server)

    assert code == 0, server.output()
    assert server.all("heartbeat")
    assert alert_texts(server) == []
