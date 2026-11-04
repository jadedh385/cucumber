"""AC1-AC5, AC7, AC8: one nightly run dumps, proves, counts, encrypts and
uploads the copy (U0.11 design §3, §5, §9).

A step that fails is in test_backup_failures.py; the deploy's copy in
test_deploy_upload.py.
"""

import fcntl
import json
import os
from datetime import UTC, datetime
from pathlib import Path

import pytest

from scripts.backup import LOCK_NAME, main
from scripts.backup_steps import AGE_HEADER, SCRATCH_DB
from scripts.server import Place
from scripts.tests.fake_server import (
    AGE_PUBLIC_KEY,
    DISCORD_WEBHOOK,
    HEARTBEAT_URL,
    NEW,
    R2_KEY_ID,
    R2_SECRET,
    R2_URL,
    TABLE_COUNTS,
    FakeServer,
    make_home,
    shell_environment,
)

TWO_AM = datetime(2026, 11, 4, 19, 0, tzinfo=UTC)  # 02:00 on 5 Nov in Bangkok
COPY = f"2026-11-05-0200-nightly-{NEW}.dump"
COUNTS = f"2026-11-05-0200-nightly-{NEW}.counts.json"
LAST_NIGHT = f"2026-11-04-0200-nightly-{NEW}.dump"  # same month: no monthly copy
LAST_MONTH = f"2026-10-31-0200-nightly-{NEW}.dump"
DEPLOY_COPY = f"2026-11-03-2140-before-{NEW}.dump"
RUN_KINDS = [
    "scratch-drop", "backup", "backup-check", "scratch-create", "scratch-restore",
    "counts", "encrypt", "upload", "heartbeat",
]  # fmt: skip


def back_up(
    tmp_path: Path,
    server: FakeServer,
    *,
    environment: str = "production",
    kept: tuple[str, ...] = (LAST_NIGHT,),
    secrets_mode: int = 0o600,
) -> tuple[int, Place]:
    """One run at 02:00, with `kept` copies already in backups/."""
    home = make_home(tmp_path, environment, current=NEW, secrets_mode=secrets_mode)
    place = Place(environment, home)
    for name in kept:
        (place.backups / name).write_bytes(b"PGDMP an older copy")
    server.clock = TWO_AM
    code = main([environment], server.tools(), shell_environment(home))
    return code, place


def in_order(kinds: list[str], expected: list[str]) -> bool:
    """`expected` appears in `kinds` in this order, others between allowed."""
    position = 0
    for kind in kinds:
        if position < len(expected) and kind == expected[position]:
            position += 1
    return position == len(expected)


def urls(server: FakeServer) -> list[str]:
    return [upload.url for upload in server.uploads]


# ------------------------------------------------------------ a good run
def test_a_good_run_does_each_step_in_order(tmp_path: Path) -> None:
    server = FakeServer()

    code, _ = back_up(tmp_path, server)

    assert code == 0, server.output()
    assert in_order(server.kinds(), RUN_KINDS), server.kinds()


def test_the_dump_is_taken_from_the_running_database(tmp_path: Path) -> None:
    server = FakeServer()

    back_up(tmp_path, server)

    dump = server.first("backup").command
    assert {"exec", "db", "pg_dump", "-Fc", "cucumber"} <= set(dump)
    assert "stop" not in server.kinds()
    assert server.app_running


def test_the_copy_is_proved_to_read_before_anything_leaves(tmp_path: Path) -> None:
    server = FakeServer()

    _, place = back_up(tmp_path, server)

    assert server.first("backup-check").stdin == place.backups / COPY
    assert server.index("backup-check") < server.index("upload")


def test_the_counts_come_from_a_scratch_restore_of_the_copy(tmp_path: Path) -> None:
    server = FakeServer()

    _, place = back_up(tmp_path, server)

    restored = server.first("scratch-restore")
    assert restored.stdin == place.backups / COPY
    assert SCRATCH_DB in server.first("counts").command
    drops = [
        index for index, kind in enumerate(server.kinds()) if kind == "scratch-drop"
    ]
    assert drops[-1] > server.index("counts"), "the scratch database is dropped after"


def test_a_leftover_scratch_database_is_dropped_first(tmp_path: Path) -> None:
    server = FakeServer()

    back_up(tmp_path, server)

    assert server.index("scratch-drop") < server.index("backup")


def test_the_counts_file_holds_the_copys_rows_and_version(tmp_path: Path) -> None:
    server = FakeServer()

    back_up(tmp_path, server)

    counts = json.loads(server.encrypted[COUNTS])
    assert counts["tables"] == TABLE_COUNTS
    assert counts["version"] == NEW
    assert counts["taken"].startswith("2026-11-05T02:00")
    assert counts["taken"].endswith("+07:00")


# ------------------------------------------------------ AC4: only ciphertext
def test_only_encrypted_files_leave_the_mac(tmp_path: Path) -> None:
    server = FakeServer()

    back_up(tmp_path, server)

    assert len(server.uploads) >= 2
    for upload in server.uploads:
        assert upload.name.endswith(".age"), upload.name
        assert upload.data.startswith(AGE_HEADER), upload.name
        assert upload.url.endswith(".age"), upload.url


def test_the_copy_and_its_counts_go_under_daily(tmp_path: Path) -> None:
    server = FakeServer()

    back_up(tmp_path, server)

    assert urls(server) == [
        f"{R2_URL}/daily/cucumber-production-{COUNTS}.age",
        f"{R2_URL}/daily/cucumber-production-{COPY}.age",
    ], "the counts first, so a copy in the bucket always has its counts"


def test_encrypting_uses_only_the_owners_public_key(tmp_path: Path) -> None:
    server = FakeServer()

    back_up(tmp_path, server)

    encrypts = server.all("encrypt")
    assert {Path(call.command[-1]).name for call in encrypts} == {COPY, COUNTS}
    for call in encrypts:
        assert call.command[call.command.index("-r") + 1] == AGE_PUBLIC_KEY
        assert "-i" not in call.command
    assert "decrypt" not in server.kinds()


def test_the_bucket_secret_is_never_on_a_command_line_or_shown(tmp_path: Path) -> None:
    server = FakeServer()

    back_up(tmp_path, server)

    for call in server.calls:
        assert not any(R2_SECRET in word for word in call.command), call.kind
    for secret in (R2_SECRET, R2_KEY_ID, DISCORD_WEBHOOK, HEARTBEAT_URL):
        assert secret not in server.output()


# ---------------------------------------------------- AC8: what is kept
def test_the_first_run_of_a_month_also_uploads_a_monthly_copy(tmp_path: Path) -> None:
    server = FakeServer()

    back_up(tmp_path, server, kept=(LAST_MONTH,))

    assert sorted(urls(server)) == sorted(
        f"{R2_URL}/{prefix}/cucumber-production-{name}.age"
        for prefix in ("daily", "monthly")
        for name in (COUNTS, COPY)
    )


def test_the_first_run_ever_also_uploads_a_monthly_copy(tmp_path: Path) -> None:
    server = FakeServer()

    back_up(tmp_path, server, kept=())

    assert sum("/monthly/" in url for url in urls(server)) == 2


def test_the_new_nightly_copy_replaces_the_last_and_deploy_copies_stay(
    tmp_path: Path,
) -> None:
    server = FakeServer()

    _, place = back_up(tmp_path, server, kept=(LAST_NIGHT, DEPLOY_COPY))

    left = sorted(path.name for path in place.backups.iterdir())
    assert left == [DEPLOY_COPY, COPY]
    assert (place.backups / COPY).stat().st_mode & 0o777 == 0o600


def test_nothing_is_deleted_from_the_bucket_by_the_mac(tmp_path: Path) -> None:
    server = FakeServer()

    back_up(tmp_path, server, kept=(LAST_NIGHT, DEPLOY_COPY))

    for call in server.calls:
        assert not any("DELETE" in word for word in call.command), call.command


# ------------------------------------------------- AC1, AC7: report, heartbeat
def test_the_heartbeat_is_the_last_thing_a_good_run_does(tmp_path: Path) -> None:
    server = FakeServer()

    back_up(tmp_path, server)

    assert server.kinds()[-1] == "heartbeat"
    assert len(server.all("heartbeat")) == 1
    assert "alert" not in server.kinds()


def test_a_good_run_ends_with_one_line_of_what_it_did(tmp_path: Path) -> None:
    server = FakeServer()

    back_up(tmp_path, server)

    done = [line for line in server.said if line.startswith("Backup done: ")]
    assert len(done) == 1, server.output()
    assert COPY in done[0]
    assert f"{sum(TABLE_COUNTS.values())} rows" in done[0]


def test_staging_takes_the_same_command(tmp_path: Path) -> None:
    server = FakeServer()

    code, _ = back_up(tmp_path, server, environment="staging")

    assert code == 0, server.output()
    assert f"{R2_URL}/daily/cucumber-staging-{COPY}.age" in urls(server)


# ------------------------------------------------- AC3: one run at a time
def test_a_second_run_while_one_holds_the_lock_exits_quietly(tmp_path: Path) -> None:
    server = FakeServer()
    home = make_home(tmp_path, "production", current=NEW)

    with (home / LOCK_NAME).open("a") as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        code = main(["production"], server.tools(), shell_environment(home))

    assert code == 0
    assert server.calls == []
    assert any("Another backup is running" in line for line in server.said)


# ---------------------------------------------------- refusals before a dump
def test_a_missing_backup_value_is_named_and_nothing_is_dumped(tmp_path: Path) -> None:
    server = FakeServer()
    home = make_home(tmp_path, "production", current=NEW)
    secrets = home / "production" / "secrets.env"
    kept = [line for line in secrets.read_text().splitlines()
            if not line.startswith("BACKUP_AGE_PUBLIC_KEY=")]  # fmt: skip
    secrets.write_text("\n".join(kept) + "\n")

    code = main(["production"], server.tools(), shell_environment(home))

    assert code == 1
    assert "BACKUP_AGE_PUBLIC_KEY" in server.output()
    assert "backup" not in server.kinds()


def test_secrets_readable_by_others_are_refused(tmp_path: Path) -> None:
    server = FakeServer()

    code, place = back_up(tmp_path, server, secrets_mode=0o644)

    assert code == 1
    assert f"chmod 600 {place.secrets}" in server.output()
    assert "backup" not in server.kinds()


@pytest.mark.parametrize("environment", ["prod", "local"])
def test_only_staging_or_production(tmp_path: Path, environment: str) -> None:
    server = FakeServer()
    home = make_home(tmp_path, "production", current=NEW)

    code = main([environment], server.tools(), shell_environment(home))

    assert code == 1
    assert server.calls == []
    assert not os.listdir(home / "production" / "backups")
