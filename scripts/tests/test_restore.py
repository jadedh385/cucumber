"""AC9-AC11: one restore command puts a copy back and proves it (U0.11
design §6.2, §6.3, §9). The real round trip is test_backup_round_trip.py.
"""

import json
from pathlib import Path

import pytest

from scripts.backup import LOCK_NAME, backup_lock
from scripts.restore import CONFIRM_WORD, main
from scripts.server import Place
from scripts.tests.fake_server import (
    COUNTS_DOCUMENT,
    LAST_EVENT,
    NEW,
    TABLE_COUNTS,
    FakeServer,
    make_home,
    shell_environment,
)

COPY = f"2026-11-05-0200-nightly-{NEW}.dump"
COUNTS = f"2026-11-05-0200-nightly-{NEW}.counts.json"
GOOD_LINE = "Restore checked: 3 tables, 0 differences, 3 batches"
STEP_KINDS = ["backup-check", "stop", "drop", "restore", "pending", "guards", "counts"]


def restore(
    tmp_path: Path,
    server: FakeServer,
    *args: str,
    environment: str = "staging",
    copy: str | None = None,
) -> tuple[int, Place]:
    """Restore COPY with its counts file, both put in backups/ first."""
    home = make_home(tmp_path, environment, current=NEW)
    place = Place(environment, home)
    (place.backups / COPY).write_bytes(b"PGDMP pretend database copy")
    (place.backups / COUNTS).write_text(json.dumps(COUNTS_DOCUMENT))
    argv = [
        environment,
        copy or str(place.backups / COPY),
        *(args or ("--counts", str(place.backups / COUNTS))),
    ]
    code = main(argv, server.tools(), shell_environment(home))
    return code, place


def in_order(kinds: list[str], expected: list[str]) -> bool:
    position = 0
    for kind in kinds:
        if position < len(expected) and kind == expected[position]:
            position += 1
    return position == len(expected)


def runs_migrations(command: list[str]) -> bool:
    """`manage.py migrate`, or the `migrate` service run as it is."""
    after_manage = "manage.py" in command and command[command.index("manage.py") + 1 :][
        :1
    ] == ["migrate"]
    return after_manage or command[-1:] == ["migrate"]


def counts_with(**changes: int | None) -> str:
    """TABLE_COUNTS as the restored database would print them, changed."""
    tables: dict[str, int] = dict(TABLE_COUNTS)
    for short, rows in changes.items():
        if rows is None:
            tables.pop(f"public.{short}")
        else:
            tables[f"public.{short}"] = rows
    return json.dumps(tables)


# ------------------------------------------------------------- a good restore
def test_a_good_restore_does_each_step_in_order(tmp_path: Path) -> None:
    server = FakeServer()

    code, _ = restore(tmp_path, server)

    assert code == 0, server.output()
    assert in_order(server.kinds(), STEP_KINDS), server.kinds()
    assert in_order(server.kinds(), ["guards", "up", "health"]), server.kinds()
    assert "projections" in server.kinds()[server.index("restore") :]


def test_a_good_restore_ends_with_the_check_line_and_the_app_up(tmp_path: Path) -> None:
    server = FakeServer()

    restore(tmp_path, server)

    assert server.said[-1] == GOOD_LINE, server.output()
    assert server.app_running


def test_the_whole_database_is_replaced_from_the_copy(tmp_path: Path) -> None:
    server = FakeServer()

    _, place = restore(tmp_path, server)

    drop = server.first("drop").command
    assert {"--force", "cucumber"} <= set(drop)
    put_back = server.first("restore")
    assert {"--create", "--exit-on-error"} <= set(put_back.command)
    assert put_back.stdin == place.backups / COPY
    assert server.first("backup-check").stdin == place.backups / COPY


def test_the_last_event_in_the_copy_is_shown_for_re_entry(tmp_path: Path) -> None:
    server = FakeServer()

    restore(tmp_path, server)

    assert str(LAST_EVENT["recorded_at"]) in server.output()


def test_a_bare_name_is_found_in_the_backups_folder(tmp_path: Path) -> None:
    server = FakeServer()

    code, place = restore(tmp_path, server, copy=COPY)

    assert code == 0, server.output()
    assert server.first("restore").stdin == place.backups / COPY


# --------------------------------------------- AC10: the check fails loudly
@pytest.mark.parametrize(
    ("restored", "named"),
    [
        (counts_with(plants=None), "public.plants: missing in the restore"),
        (counts_with(events=6), "public.events: copy 7, restored 6"),
        (counts_with(photos=0), "public.photos: not in the copy"),
    ],
)
def test_a_count_that_differs_fails_names_the_table_and_stops_the_app(
    tmp_path: Path, restored: str, named: str
) -> None:
    server = FakeServer(table_counts=[restored])

    code, _ = restore(tmp_path, server)

    assert code == 1
    assert named in server.said, server.output()
    assert not server.app_running, "a restore that isn't proven is not shown to staff"


def test_check_projections_failing_fails_the_restore(tmp_path: Path) -> None:
    server = FakeServer(failing={"projections"})

    code, _ = restore(tmp_path, server)

    assert code == 1
    assert "pretend projections error" in server.output()
    assert GOOD_LINE not in server.said
    assert not server.app_running


# ------------------------------------- pending, unknown, protections: stop
def test_a_copy_newer_than_this_version_stops_with_the_app_stopped(
    tmp_path: Path,
) -> None:
    server = FakeServer(pending_outputs=['{"pending": [], "unknown": ["core.0099_x"]}'])

    code, _ = restore(tmp_path, server)

    assert code == 1
    assert "older than the copy" in server.output()
    assert not server.app_running
    assert "counts" not in server.kinds()


def test_a_copy_older_than_this_version_says_which_version_to_deploy(
    tmp_path: Path,
) -> None:
    server = FakeServer(pending_outputs=['{"pending": ["core.0099_x"], "unknown": []}'])

    code, _ = restore(tmp_path, server)

    assert code == 1
    assert f"Deploy {NEW} first" in server.output()
    assert not any(runs_migrations(call.command) for call in server.calls), (
        "never silently fixed"
    )
    assert not server.app_running


def test_protections_that_are_off_stop_with_the_app_stopped(tmp_path: Path) -> None:
    server = FakeServer(guard_results=["audit trigger missing on events"])

    code, _ = restore(tmp_path, server)

    assert code == 1
    assert "audit trigger missing on events" in server.output()
    assert not server.app_running


# ----------------------------------------- refusals: nothing is changed
def assert_nothing_changed(server: FakeServer) -> None:
    assert not {"stop", "drop", "restore"} & set(server.kinds()), server.kinds()
    assert server.app_running


def test_a_copy_that_does_not_read_changes_nothing(tmp_path: Path) -> None:
    server = FakeServer(listing="; Archive created at 2026-11-05 02:00:00\n")

    code, _ = restore(tmp_path, server)

    assert code == 1
    assert_nothing_changed(server)


def test_a_copy_that_does_not_exist_is_refused(tmp_path: Path) -> None:
    server = FakeServer()

    code, _ = restore(tmp_path, server, copy="2020-01-01-0200-nightly-2020.01.1.dump")

    assert code == 1
    assert server.calls == []


def test_a_restore_without_counts_is_refused(tmp_path: Path) -> None:
    server = FakeServer()
    home = make_home(tmp_path, "staging", current=NEW)
    copy = home / "staging" / "backups" / COPY
    copy.write_bytes(b"PGDMP pretend database copy")

    code = main(["staging", str(copy)], server.tools(), shell_environment(home))

    assert code == 1
    assert "--counts" in server.output()
    assert server.calls == []


def test_production_needs_the_flag(tmp_path: Path) -> None:
    server = FakeServer()

    code, _ = restore(tmp_path, server, environment="production")

    assert code == 1
    assert "--production" in server.output()
    assert_nothing_changed(server)


@pytest.mark.parametrize("typed", ["", "yes", "Production", "staging"])
def test_production_needs_the_word_typed(tmp_path: Path, typed: str) -> None:
    server = FakeServer(answers=[typed])

    code, _ = restore_production(
        tmp_path, server, ("--counts", "COUNTS", "--production")
    )

    assert code == 1
    assert len(server.asked) == 1
    assert CONFIRM_WORD in server.asked[0]
    assert_nothing_changed(server)


def test_production_goes_ahead_when_the_word_is_typed(tmp_path: Path) -> None:
    server = FakeServer(answers=[CONFIRM_WORD])

    code, _ = restore_production(
        tmp_path, server, ("--counts", "COUNTS", "--production")
    )

    assert code == 0, server.output()
    assert server.said[-1] == GOOD_LINE


def restore_production(
    tmp_path: Path, server: FakeServer, args: tuple[str, ...]
) -> tuple[int, Place]:
    """`args` with COUNTS standing for the counts file's path."""
    place = Place("production", tmp_path / "cucumber")
    counts = str(place.backups / COUNTS)
    return restore(
        tmp_path,
        server,
        *(counts if arg == "COUNTS" else arg for arg in args),
        environment="production",
    )


# --------------------------------- AC11: a deploy's copy, with what it undoes
def test_a_rollback_counts_the_database_before_replacing_it(tmp_path: Path) -> None:
    server = FakeServer(table_counts=[counts_with(events=8), counts_with()])

    restore(tmp_path, server, "--counts-from-source", "--expect-loss")

    assert server.index("counts") < server.index("drop")


def test_a_rollback_lists_what_it_undoes_and_passes_when_loss_is_expected(
    tmp_path: Path,
) -> None:
    server = FakeServer(table_counts=[counts_with(events=8), counts_with()])

    code, _ = restore(tmp_path, server, "--counts-from-source", "--expect-loss")

    assert code == 0, server.output()
    assert "public.events: copy 8, restored 7" in server.said
    assert server.app_running


def test_a_rollback_that_loses_rows_fails_without_expect_loss(tmp_path: Path) -> None:
    server = FakeServer(table_counts=[counts_with(events=8), counts_with()])

    code, _ = restore(tmp_path, server, "--counts-from-source")

    assert code == 1
    assert "public.events: copy 8, restored 7" in server.said


def test_a_rollback_still_fails_on_a_missing_table(tmp_path: Path) -> None:
    """Expected loss is rows, never a whole table."""
    server = FakeServer(table_counts=[counts_with(), counts_with(plants=None)])

    code, _ = restore(tmp_path, server, "--counts-from-source", "--expect-loss")

    assert code == 1
    assert "public.plants: missing in the restore" in server.said


# --------------------------------------------- a copy from the bucket (.age)
def test_an_encrypted_copy_is_decrypted_with_the_key_the_owner_names(
    tmp_path: Path,
) -> None:
    key = tmp_path / "owner-key.txt"
    key.write_text("AGE-SECRET-KEY-PRETEND")
    server = FakeServer(answers=[str(key)])
    home = make_home(tmp_path, "staging", current=NEW)
    downloads = tmp_path / "downloads"
    downloads.mkdir()
    copy = downloads / f"{COPY}.age"
    counts = downloads / f"{COUNTS}.age"
    copy.write_bytes(b"age-encryption.org/v1\npretend")
    counts.write_bytes(b"age-encryption.org/v1\npretend")

    code = main(
        ["staging", str(copy), "--counts", str(counts)],
        server.tools(),
        shell_environment(home),
    )

    assert code == 0, server.output()
    assert len(server.asked) == 1, "asked once for the key, for both files"
    for call in server.all("decrypt"):
        assert call.command[call.command.index("-i") + 1] == str(key)
    restored_from = server.first("restore").stdin
    assert restored_from is not None
    assert restored_from != copy
    assert not restored_from.exists(), "the plain copy is deleted afterwards"
    assert sorted(path.name for path in downloads.iterdir()) == [
        f"{COUNTS}.age",
        f"{COPY}.age",
    ]
    assert key.read_text() == "AGE-SECRET-KEY-PRETEND"
    assert "AGE-SECRET-KEY" not in server.output()
    assert not any("AGE-SECRET-KEY" in w for c in server.calls for w in c.command)
    for path in tmp_path.rglob("*"):
        if path != key and path.is_file():
            assert b"AGE-SECRET-KEY" not in path.read_bytes(), path


def test_a_decrypted_copy_is_deleted_even_when_the_restore_fails(
    tmp_path: Path,
) -> None:
    key = tmp_path / "owner-key.txt"
    key.write_text("AGE-SECRET-KEY-PRETEND")
    server = FakeServer(answers=[str(key)], failing={"restore"})
    home = make_home(tmp_path, "staging", current=NEW)
    copy = tmp_path / f"{COPY}.age"
    copy.write_bytes(b"age-encryption.org/v1\npretend")
    counts = home / "staging" / "backups" / COUNTS
    counts.write_text(json.dumps(COUNTS_DOCUMENT))

    code = main(
        ["staging", str(copy), "--counts", str(counts)],
        server.tools(),
        shell_environment(home),
    )

    assert code == 1
    restored_from = server.first("restore").stdin
    assert restored_from is not None
    assert not restored_from.exists()
    assert not server.app_running


# ---------------------------------------- G4: nothing is dropped unsaved
def test_the_live_database_is_copied_before_it_is_dropped(tmp_path: Path) -> None:
    server = FakeServer()

    code, place = restore(tmp_path, server)

    assert code == 0, server.output()
    assert server.index("backup") < server.index("drop")
    saved = list(place.backups.glob("*-prerestore-*.dump"))
    assert len(saved) == 1
    assert server.first("backup").stdout == saved[0]


def test_a_live_database_that_cannot_be_copied_is_not_dropped(tmp_path: Path) -> None:
    server = FakeServer(failing={"backup"})

    code, place = restore(tmp_path, server)

    assert code == 1
    assert "drop" not in server.kinds()
    assert list(place.backups.glob("*-prerestore-*.dump")) == []
    assert "--without-saving" in server.output()


def test_a_database_already_gone_can_be_replaced_without_saving_it(
    tmp_path: Path,
) -> None:
    """A retry after a restore failed past the drop: nothing is left to save."""
    server = FakeServer(failing={"backup"})

    code, _ = restore(tmp_path, server, "--counts", COUNTS, "--without-saving")

    assert code == 0, server.output()
    assert "backup" not in server.kinds()
    assert "restore" in server.kinds()


def test_a_restore_while_a_backup_runs_is_refused_and_changes_nothing(
    tmp_path: Path,
) -> None:
    server = FakeServer()
    home = tmp_path / "cucumber"
    home.mkdir()

    with backup_lock(home / LOCK_NAME) as free:
        assert free
        code, _ = restore(tmp_path, server)

    assert code == 1
    assert "backup is running" in server.output()
    assert_nothing_changed(server)


def test_a_rollback_that_gains_rows_fails_even_with_expect_loss(tmp_path: Path) -> None:
    server = FakeServer(table_counts=[counts_with(events=6), counts_with()])

    code, _ = restore(tmp_path, server, "--counts-from-source", "--expect-loss")

    assert code == 1
    assert "public.events: copy 6, restored 7" in server.said
