"""Copy the database off the Mac, encrypted (U0.11 design §3-§5, AC1-AC8).

    uv run --no-dev python -m scripts.backup production

Run at 02:00 by the `launchd` agent in deploy/. Dumps, proves the copy reads,
counts its rows in a scratch restore, encrypts the copy and its counts with
the Owner's public key, uploads both to the bucket, keeps the plain copy as
the last nightly one, and pings the heartbeat. A failed step stops the run
and is sent to Discord; the heartbeat is pinged only after a good upload.
"""

import argparse
import fcntl
import json
import os
import tempfile
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from scripts.backup_steps import (
    DAILY,
    LAST_EVENT_SQL,
    MONTHLY,
    NIGHTLY,
    SCRATCH_DB,
    TABLE_COUNTS_SQL,
    alert_text,
    copy_name,
    copy_version,
    counts_file,
    counts_name,
    is_first_of_month,
    object_key,
    parse_table_counts,
)
from scripts.server import (
    PRIVATE_FILE,
    Place,
    ServerError,
    Tools,
    check_copy,
    check_secrets_private,
    compose_command,
    compose_environment,
    current_version,
    dump_copy,
    format_duration,
    new_copy_file,
    place_for,
    private_folder,
    read_secrets,
    real_tools,
)

# The values in secrets.env the backup reads (design §3, §5).
BACKUP_SECRETS = (
    "BACKUP_AGE_PUBLIC_KEY",
    "BACKUP_R2_URL",  # https://<account>.r2.cloudflarestorage.com/<bucket>
    "BACKUP_R2_ACCESS_KEY_ID",
    "BACKUP_R2_SECRET_ACCESS_KEY",
    "BACKUP_DISCORD_WEBHOOK",
    "BACKUP_HEARTBEAT_URL",
)
# Never shown in the log or in Discord, even inside a failed command's text.
HIDDEN = (
    "BACKUP_R2_ACCESS_KEY_ID",
    "BACKUP_R2_SECRET_ACCESS_KEY",
    "BACKUP_DISCORD_WEBHOOK",
    "BACKUP_HEARTBEAT_URL",
)
LOCK_NAME = "backup.lock"  # in ~/cucumber, beside deploy.lock
R2_SIGNING = "aws:amz:auto:s3"  # curl --aws-sigv4: R2's region is always `auto`
PING_SECONDS = "30"
DISCORD_LIMIT = 1900  # Discord refuses messages over 2000 characters


class StepFailed(Exception):
    """A backup step that stopped the run; `step` is the name the alert shows."""

    def __init__(self, step: str, error: object) -> None:
        super().__init__(str(error))
        self.step = step


@contextmanager
def step(name: str) -> Iterator[None]:
    try:
        yield
    except (RuntimeError, ServerError, ValueError, OSError) as error:
        raise StepFailed(name, error) from error


@dataclass(frozen=True)
class Backup:
    """One run: where, with which values, and the tools to do it with."""

    place: Place
    version: str
    tools: Tools
    shell: Mapping[str, str]
    secrets: Mapping[str, str]
    started: datetime

    def say(self, line: str) -> None:
        self.tools.say(self.hide(line))

    def hide(self, text: str) -> str:
        for name in HIDDEN:
            text = text.replace(self.secrets[name], "…")
        return text

    def compose(
        self, *args: str, stdin: Path | None = None, stdout: Path | None = None
    ) -> str:
        """`docker compose` for this environment, as the deploy runs it."""
        command = compose_command(self.place, *args)
        env = compose_environment(
            self.shell, CUCUMBER_VERSION=self.version, IMAGE_NAME=self.place.image
        )
        return self.tools.run(command, env, stdin=stdin, stdout=stdout)

    def db(
        self, *args: str, stdin: Path | None = None, stdout: Path | None = None
    ) -> str:
        """A command in the `db` container."""
        return self.compose("exec", "-T", "db", *args, stdin=stdin, stdout=stdout)

    def curl(self, *args: str) -> str:
        return self.tools.run(["curl", "--fail", "--silent", "--show-error", *args])


@contextmanager
def backup_lock(path: Path) -> Iterator[bool]:
    """One backup at a time (AC3); False when another holds it. A crash leaves
    no stale lock."""
    with path.open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        yield True


# ------------------------------------------------------------ the steps
def drop_scratch(run: Backup) -> None:
    run.db("dropdb", "-U", "postgres", "--if-exists", "--force", SCRATCH_DB)


def psql(run: Backup, sql: str) -> str:
    return run.db(
        "psql", "-U", "postgres", "-X", "-A", "-t", "-d", SCRATCH_DB, "-c", sql
    )


def count_copy(
    run: Backup, copy: Path
) -> tuple[dict[str, int], dict[str, object] | None]:
    """Restore the copy into the scratch database and count it (design §3.1)."""
    try:
        run.db("createdb", "-U", "postgres", SCRATCH_DB)
        run.db(
            "pg_restore", "-U", "postgres", "--no-owner", "-d", SCRATCH_DB, stdin=copy
        )
        tables = parse_table_counts(psql(run, TABLE_COUNTS_SQL))
        newest = psql(run, LAST_EVENT_SQL).strip()
        last_event = json.loads(newest.splitlines()[-1]) if newest else None
        if last_event is not None and not isinstance(last_event, dict):
            raise ValueError("The newest event was not an object.")
        return tables, last_event
    finally:
        try:
            drop_scratch(run)
        except RuntimeError as error:
            run.say(f"Couldn't drop {SCRATCH_DB}: {error}")  # the next run drops it


def encrypt(run: Backup, source: Path) -> Path:
    target = source.with_name(source.name + ".age")
    run.tools.run(
        [
            "age",
            "-r",
            run.secrets["BACKUP_AGE_PUBLIC_KEY"],
            "-o",
            str(target),
            str(source),
        ]
    )
    return target


def put(run: Backup, prefix: str, encrypted: Path, config: Path) -> None:
    """One PUT; the bucket keeps an object whole or not at all (design §3)."""
    name = encrypted.name.removesuffix(".age")
    key = object_key(prefix, run.place.environment, name)
    url = f"{run.secrets['BACKUP_R2_URL']}/{key}"
    run.curl(
        "--aws-sigv4",
        R2_SIGNING,
        "-K",
        str(config),
        "--upload-file",
        str(encrypted),
        url,
    )


def send_copy(run: Backup, copy: Path, *, monthly: bool) -> int:
    """Steps 4-6: count the copy, encrypt it and its counts, upload both.

    Returns the rows counted. Whatever it makes beside the copy is deleted
    again, on success or not.
    """
    counts_path = copy.with_name(counts_name(copy.name))
    made = [counts_path]
    try:
        with step("counts"):
            tables, last_event = count_copy(run, copy)
            counts_path.touch(mode=PRIVATE_FILE)
            counts_path.write_text(
                counts_file(
                    run.tools.now(),
                    copy_version(copy.name),
                    tables.get("public.django_migrations", 0),
                    tables,
                    last_event,
                )
            )
        with step("encrypt"):
            counts_age = encrypt(run, counts_path)
            made.append(counts_age)
            copy_age = encrypt(run, copy)
            made.append(copy_age)
        with step("upload"), tempfile.TemporaryDirectory() as folder:
            # The secret goes to curl in a private file, never on a command line.
            config = Path(folder) / "curl.conf"
            config.touch(mode=PRIVATE_FILE)
            config.write_text(
                f'user = "{run.secrets["BACKUP_R2_ACCESS_KEY_ID"]}:'
                f'{run.secrets["BACKUP_R2_SECRET_ACCESS_KEY"]}"\n'
            )
            for prefix in (DAILY, MONTHLY) if monthly else (DAILY,):
                put(run, prefix, counts_age, config)  # counts first
                put(run, prefix, copy_age, config)
        return sum(tables.values())
    finally:
        for path in made:
            path.unlink(missing_ok=True)


def alert(run: Backup, step_name: str, error: object) -> None:
    """Tell the Owner on Discord; an alert that fails is logged, not raised."""
    text = alert_text(step_name, run.place.environment, run.hide(str(error)))
    message = json.dumps({"content": text[:DISCORD_LIMIT]})
    try:
        run.curl(
            "--max-time", PING_SECONDS, "-X", "POST",
            "-H", "Content-Type: application/json", "-d", message,
            run.secrets["BACKUP_DISCORD_WEBHOOK"],
        )  # fmt: skip
    except RuntimeError as problem:
        run.say(f"Couldn't send the alert: {problem}")


def fail(run: Backup, failure: StepFailed) -> int:
    run.say(f"Backup failed at {failure.step}: {failure}")
    alert(run, failure.step, failure)
    return 1


def newest_nightly(place: Place) -> str | None:
    names = sorted(path.name for path in place.backups.glob(f"*-{NIGHTLY}-*.dump"))
    return names[-1] if names else None


def replace_old_nightly(place: Place, copy: Path) -> None:
    """The new nightly copy is the only one kept; deploy copies are not touched."""
    for old in place.backups.glob(f"*-{NIGHTLY}-*.dump"):
        if old != copy:
            old.unlink()


def ping(run: Backup) -> None:
    """The heartbeat, last and only after a good upload (design §5)."""
    try:
        run.curl("--max-time", PING_SECONDS, run.secrets["BACKUP_HEARTBEAT_URL"])
    except RuntimeError as error:
        run.say(f"Couldn't ping the heartbeat: {error}")


def nightly(run: Backup) -> int:
    previous = newest_nightly(run.place)
    copy = run.place.backups / copy_name(run.started, NIGHTLY, run.version)
    try:
        with step("counts"):
            drop_scratch(run)  # a leftover from a crashed run
        with step("dump"):
            private_folder(run.place.backups)
            new_copy_file(copy)
        try:
            with step("dump"):
                dump_copy(run.compose, copy)
            with step("read check"):
                check_copy(run.compose, copy)
            rows = send_copy(
                run, copy, monthly=is_first_of_month(run.started, previous)
            )
        except BaseException:
            # A copy that was cut off or never left the Mac is not kept: left
            # behind it would pass for this month's, and skip the monthly.
            copy.unlink(missing_ok=True)
            raise
    except StepFailed as failure:
        return fail(run, failure)
    try:
        replace_old_nightly(run.place, copy)
    except OSError as error:  # the copy is safely off the Mac; do not fail the run
        run.say(f"Couldn't remove the old nightly copy: {error}")
    took = format_duration((run.tools.now() - run.started).total_seconds())
    size = copy.stat().st_size
    run.say(f"Backup done: {copy.name}, {size:,} bytes, {rows} rows, took {took}.")
    ping(run)
    return 0


def upload_copy(
    place: Place, tools: Tools, shell: Mapping[str, str], copy: Path
) -> bool:
    """Send a copy the deploy made (design §4.2); False if it did not get there.

    An alert has been sent when it did not. No monthly copy and no heartbeat:
    those are the nightly run's.
    """
    try:
        run = start(place, tools, shell, copy_version(copy.name))
    except ServerError as error:
        tools.say(f"Couldn't upload {copy.name}: {error}")
        return False
    with backup_lock(place.home / LOCK_NAME) as free:
        if not free:
            run.say("Another backup is running, so this copy was not uploaded.")
            return False
        try:
            with step("counts"):
                drop_scratch(run)
            send_copy(run, copy, monthly=False)
        except StepFailed as failure:
            fail(run, failure)
            return False
    return True


def start(place: Place, tools: Tools, shell: Mapping[str, str], version: str) -> Backup:
    """The secrets checked and read; ServerError says what is wrong."""
    check_secrets_private(place)
    secrets = read_secrets(place)
    missing = [name for name in BACKUP_SECRETS if not secrets.get(name)]
    if missing:
        raise ServerError(f"{place.secrets} has no {', '.join(missing)}.")
    return Backup(place, version, tools, shell, secrets, tools.now())


def main(
    argv: Sequence[str] | None = None,
    tools: Tools | None = None,
    os_environ: Mapping[str, str] | None = None,
) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m scripts.backup", description="Back up the database off the Mac."
    )
    parser.add_argument("environment", help="staging or production")
    args = parser.parse_args(argv)
    tools = tools or real_tools()
    shell = os.environ if os_environ is None else os_environ
    try:
        place = place_for(args.environment, shell)
        version = current_version(place)
        if version is None:
            raise ServerError(f"Nothing is deployed on {place.environment} yet.")
        run = start(place, tools, shell, version)
    except ServerError as error:
        tools.say(f"Stopped: {error}")
        return 1
    with backup_lock(place.home / LOCK_NAME) as free:
        if not free:
            run.say("Another backup is running; this one is skipped.")
            return 0
        return nightly(run)


if __name__ == "__main__":
    raise SystemExit(main())
