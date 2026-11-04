"""Put one copy of the database back and prove it (U0.11 design §6, AC9-AC11).

    uv run --no-dev python -m scripts.restore staging <copy> --counts <counts>
    uv run --no-dev python -m scripts.restore production <copy> --counts <counts> \
        --production
    uv run --no-dev python -m scripts.restore staging <copy> --counts-from-source \
        --expect-loss

`<copy>` is a `.dump`, a `.dump.age` from the bucket (it asks where the
private key is), or a bare name found in the environment's backups folder.
The one path for a deploy rollback, the drill and a host move: checks the
copy reads, stops the app, replaces the whole database, checks migrations
and protections, starts the app, then compares every table's rows with the
counts and runs `check_projections`. The app is left stopped unless the
check passes.
"""

import argparse
import os
import tempfile
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from scripts.backup import LOCK_NAME, backup_lock
from scripts.backup_steps import (
    TABLE_COUNTS_SQL,
    Counts,
    check_line,
    compare_counts,
    copy_name,
    copy_version,
    difference_lines,
    parse_table_counts,
    read_counts,
)
from scripts.deploy import CHECK_GUARDS, deploy_lock, parse_pending
from scripts.server import (
    DB_NAME,
    Place,
    ServerError,
    Tools,
    app_answers,
    check_copy,
    check_secrets_private,
    compose_command,
    compose_environment,
    current_version,
    place_for,
    private_folder,
    read_secrets,
    real_tools,
    save_checked_copy,
)

CONFIRM_WORD = "production"  # typed to replace the production database
AGE_SUFFIX = ".age"
Compose = Callable[..., str]


def parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m scripts.restore",
        description="Put one copy of the database back and prove it.",
    )
    parser.add_argument("environment", help="staging or production")
    parser.add_argument("copy", help="a .dump, a .dump.age, or a name in backups/")
    parser.add_argument("--counts", help="the copy's counts file (.json or .json.age)")
    parser.add_argument(
        "--counts-from-source",
        action="store_true",
        help="count this database first (a rollback of a deploy's copy)",
    )
    parser.add_argument(
        "--expect-loss",
        action="store_true",
        help="rows lost since the copy are expected (a rollback)",
    )
    parser.add_argument(
        "--production", action="store_true", help="allow replacing production"
    )
    parser.add_argument(
        "--without-saving",
        action="store_true",
        help="don't save the database first (it is gone after a failed restore)",
    )
    return parser


def find_copy(place: Place, name: str) -> Path:
    given = Path(name).expanduser()
    for candidate in (given, place.backups / name):
        if candidate.is_file():
            return candidate.absolute()
    raise ServerError(f"There is no copy {name}.")


def confirm_production(tools: Tools, args: argparse.Namespace) -> None:
    """Restore replaces the whole database, so production asks twice."""
    if args.environment != "production":
        return
    if not args.production:
        raise ServerError(
            "That would replace the production database. Add --production to go on"
        )
    typed = tools.ask(
        f"This replaces the whole production database. Type {CONFIRM_WORD} to go on: "
    )
    if typed.strip() != CONFIRM_WORD:
        raise ServerError("You chose not to go on")


def decrypted(tools: Tools, path: Path, folder: Path, key: list[str]) -> Path:
    """`path` itself, or its plain twin in `folder` when it is a .age file.

    Asks for the private key's place once, and only ever passes it to `age`.
    """
    if path.suffix != AGE_SUFFIX:
        return path
    if not key:
        answer = tools.ask("Where is your age private key (a file)? ").strip()
        if not Path(answer).expanduser().is_file():
            raise ServerError(f"There is no key file {answer!r}.")
        key.append(str(Path(answer).expanduser()))
    plain = folder / path.name.removesuffix(AGE_SUFFIX)
    tools.run(["age", "-d", "-i", key[0], "-o", str(plain), str(path)])
    return plain


def source_counts(compose: Compose, database: str) -> dict[str, int]:
    output = compose(
        "exec", "-T", "db", "psql", "-U", "postgres", "-X", "-A", "-t",
        "-d", database, "-c", TABLE_COUNTS_SQL,
    )  # fmt: skip
    return parsed_counts(output)


def parsed_counts(output: str) -> dict[str, int]:
    try:
        return parse_table_counts(output)
    except ValueError as error:
        raise ServerError(f"Couldn't read the table counts: {error}") from None


def check_migrations(compose: Compose, copy: Path) -> None:
    """Step 5: neither silently fixed; the Owner deploys the right version."""
    pending = parse_pending(
        compose("run", "--rm", "migrate", "python", "manage.py", "pending_migrations")
    )
    if pending.unknown:
        raise ServerError(
            "This version is older than the copy: the database has changes it "
            f"doesn't know ({', '.join(pending.unknown)}). Deploy the version the "
            "copy came from, or a newer one, then restore"
        )
    if pending.to_run:
        try:
            version = copy_version(copy.name.removesuffix(AGE_SUFFIX))
        except IndexError:
            version = "the version in the copy's name"
        raise ServerError(
            f"The copy is older than this version ({', '.join(pending.to_run)} "
            f"are not in it). Deploy {version} first, then restore"
        )


def check_restored(
    compose: Compose,
    expected: Mapping[str, int],
    *,
    expect_loss: bool,
    say: Callable[[str], None],
) -> None:
    """Step 8 (design §6.3): every table and count, then check_projections."""
    restored = source_counts(compose, DB_NAME)
    differences = compare_counts(expected, restored)
    for line in difference_lines(differences):
        say(line)
    # Expected loss is rows gone, never a whole table or rows gained.
    allowed = (
        expect_loss
        and not (differences.missing or differences.extra)
        and all(restored <= was for _, was, restored in differences.changed)
    )
    if not differences.none and not allowed:
        raise ServerError("The restored database does not match the copy")
    compose("exec", "-T", "app", "python", "manage.py", "check_projections")
    say(check_line(restored, differences))


def save_live_database(
    place: Place, compose: Compose, tools: Tools, version: str
) -> None:
    """The database about to be dropped is kept (G4), so a restore that fails
    or was the wrong copy can be put back. It may be empty or half built."""
    private_folder(place.backups)
    saved = place.backups / copy_name(tools.now(), "prerestore", version)
    try:
        save_checked_copy(compose, saved, may_be_empty=True)
    except (RuntimeError, ServerError) as error:
        raise ServerError(
            f"Couldn't save the database before replacing it ({error}). If it "
            "is already gone (a restore that failed), run again with "
            "--without-saving"
        ) from None
    tools.say(f"The database as it was is saved as {saved.name}")


def replace_database(
    compose: Compose, copy: Path, secrets: Mapping[str, str], tools: Tools
) -> None:
    """Steps 4, 5, 6 and 7: put the copy in, check it fits, start the app."""
    compose(
        "exec",
        "-T",
        "db",
        "dropdb",
        "-U",
        "postgres",
        "--force",
        "--if-exists",
        DB_NAME,
    )
    compose(
        "exec", "-T", "db", "pg_restore", "-U", "postgres", "--create",
        "--exit-on-error", "-d", "postgres", stdin=copy,
    )  # fmt: skip
    check_migrations(compose, copy)
    tools.say("Checking the database's protections")
    try:
        compose(*CHECK_GUARDS)
    except RuntimeError as error:
        raise ServerError(
            f"The database's protections are not all on: {error}"
        ) from None
    compose("up", "-d")
    if not app_answers(tools, secrets):
        raise ServerError("The app did not answer after the restore")


def restore(
    place: Place, args: argparse.Namespace, tools: Tools, shell: Mapping[str, str]
) -> int:
    secrets = read_secrets(place)
    version = current_version(place)
    if version is None:
        raise ServerError(
            f"Nothing is deployed on {place.environment} yet. Deploy first"
        )
    environment = compose_environment(
        shell, CUCUMBER_VERSION=version, IMAGE_NAME=place.image
    )

    def compose(
        *words: str, stdin: Path | None = None, stdout: Path | None = None
    ) -> str:
        command = compose_command(place, *words)
        return tools.run(command, environment, stdin=stdin, stdout=stdout)

    key: list[str] = []
    with tempfile.TemporaryDirectory() as folder:  # plain files live only here
        copy = decrypted(tools, find_copy(place, args.copy), Path(folder), key)
        counts: Counts | None = None
        if args.counts:
            counts_path = decrypted(
                tools, find_copy(place, args.counts), Path(folder), key
            )
            try:
                counts = read_counts(counts_path.read_text())
            except ValueError as error:
                raise ServerError(str(error)) from None
        tools.say("Checking the copy reads")
        check_copy(compose, copy)
        if counts and counts.last_event:
            tools.say(
                f"The copy holds entries up to {counts.last_event.get('recorded_at')}"
                f" (event {counts.last_event.get('id')}). Anything keyed after that "
                "must be keyed again."
            )
        tools.say("Stopping the app")
        compose("stop", "app")
        try:
            if not args.without_saving:
                save_live_database(place, compose, tools, version)
            expected = counts.tables if counts else source_counts(compose, DB_NAME)
            tools.say(f"Replacing the database with {args.copy}")
            replace_database(compose, copy, secrets, tools)
            check_restored(
                compose, expected, expect_loss=args.expect_loss, say=tools.say
            )
        except (RuntimeError, ServerError) as error:
            # A restore that is not proven is never put in front of staff.
            tools.say(f"Stopped: {str(error).rstrip('.')}. The app is stopped.")
            try:
                compose("stop", "app")
            except RuntimeError as problem:
                tools.say(f"Couldn't stop the app: {problem}")
            return 1
    return 0


def main(
    argv: Sequence[str] | None = None,
    tools: Tools | None = None,
    os_environ: Mapping[str, str] | None = None,
) -> int:
    args = parser().parse_args(argv)
    tools = tools or real_tools()
    shell = os.environ if os_environ is None else os_environ
    try:
        if not args.counts and not args.counts_from_source:
            raise ServerError(
                "Give --counts FILE (the copy's counts) or --counts-from-source"
            )
        place = place_for(args.environment, shell)
        find_copy(place, args.copy)
        confirm_production(tools, args)
        check_secrets_private(place)
        with deploy_lock(place.lock), backup_lock(place.home / LOCK_NAME) as free:
            if not free:
                raise ServerError("A backup is running. Try again in a few minutes")
            return restore(place, args, tools, shell)
    except (ServerError, RuntimeError) as error:
        tools.say(f"Stopped: {error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
