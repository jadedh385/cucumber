"""AC10, AC11: one real round trip, with PostgreSQL 17's own tools (U0.11
design §9).

Dumps the test database as the backup does (`pg_dump -Fc`), restores it into
a second database, and counts both with the backup's SQL: an untouched copy
has no differences, and one row taken out is named. Needs `pg_dump`,
`pg_restore` and `psql` 17 on the PATH (CI installs them; on a Mac,
`brew install postgresql@17`).
"""

import os
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from django.db import connection
from psycopg import sql

from scripts.backup_steps import (
    TABLE_COUNTS_SQL,
    compare_counts,
    difference_lines,
    parse_table_counts,
)

pytestmark = pytest.mark.django_db(transaction=True)

POSTGRES_MAJOR = "17"


def tool(name: str) -> str:
    found = shutil.which(name)
    if found is None:
        pytest.fail(f"{name} is not on the PATH: install the PostgreSQL 17 client")
    version = subprocess.run(
        [found, "--version"], capture_output=True, text=True, check=True
    ).stdout
    if f"PostgreSQL) {POSTGRES_MAJOR}." not in version:
        pytest.fail(f"{name} must be PostgreSQL {POSTGRES_MAJOR}, not: {version}")
    return found


def run(*command: str) -> str:
    settings = connection.settings_dict
    env = {
        **os.environ,
        "PGHOST": str(settings["HOST"]),
        "PGPORT": str(settings["PORT"]),
        "PGUSER": str(settings["USER"]),
        "PGPASSWORD": str(settings["PASSWORD"]),
    }
    finished = subprocess.run(command, capture_output=True, text=True, env=env)
    assert finished.returncode == 0, finished.stderr
    return finished.stdout


def owner_connection(
    database: str | None = None,
) -> psycopg.Connection[tuple[object, ...]]:
    settings = connection.settings_dict
    return psycopg.connect(
        dbname=database or settings["NAME"],
        user=settings["USER"],
        password=settings["PASSWORD"],
        host=settings["HOST"],
        port=settings["PORT"],
        autocommit=True,
    )


@pytest.fixture
def restored(tmp_path: Path) -> Iterator[str]:
    """The test database dumped and restored into `<name>_restored`."""
    source = str(connection.settings_dict["NAME"])
    target = f"{source}_restored"
    copy = tmp_path / "copy.dump"
    run(tool("pg_dump"), "-Fc", "-f", str(copy), source)
    with owner_connection() as admin:
        admin.execute(
            sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(target))
        )
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(target)))
    try:
        run(
            tool("pg_restore"), "--no-owner", "--no-privileges", "--exit-on-error",
            "-d", target, str(copy),
        )  # fmt: skip
        yield target
    finally:
        with owner_connection() as admin:
            # No WITH (FORCE): it fails if autovacuum is in the copy, which our
            # role may not terminate. A plain drop stops autovacuum itself.
            admin.execute(
                sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(target))
            )


def counts_in(database: str) -> dict[str, int]:
    output = run(tool("psql"), "-X", "-A", "-t", "-d", database, "-c", TABLE_COUNTS_SQL)
    return parse_table_counts(output)


def test_an_untouched_round_trip_has_no_differences(restored: str) -> None:
    source = counts_in(str(connection.settings_dict["NAME"]))

    differences = compare_counts(source, counts_in(restored))

    assert differences.none, difference_lines(differences)
    assert "public.django_migrations" in source


def test_a_row_missing_after_the_round_trip_is_named(restored: str) -> None:
    source = counts_in(str(connection.settings_dict["NAME"]))
    with owner_connection(restored) as copy:
        copy.execute(
            "DELETE FROM django_migrations "
            "WHERE id = (SELECT max(id) FROM django_migrations)"
        )

    lines = difference_lines(compare_counts(source, counts_in(restored)))

    rows = source["public.django_migrations"]
    assert lines == [f"public.django_migrations: copy {rows}, restored {rows - 1}"]
