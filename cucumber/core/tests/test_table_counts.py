"""AC10: `cucumber_table_counts` counts every table, exactly (U0.11 design §6.1).

The restore check compares these numbers with the ones stored with a copy,
so they must cover every table and come from one moment. The commands run
in their own transaction, so these tests commit (`transaction=True`).
"""

import json
from collections.abc import Iterator
from io import StringIO

import pytest
from django.core.management import call_command
from django.db import connection
from django.test.utils import CaptureQueriesContext
from psycopg import sql

from cucumber.core.management.commands import cucumber_table_counts
from scripts import backup_steps

pytestmark = pytest.mark.django_db(transaction=True)

PROBE = "u0_11_probe"


def table_counts() -> dict[str, int]:
    out = StringIO()
    call_command("cucumber_table_counts", stdout=out)
    lines = out.getvalue().strip().splitlines()
    assert len(lines) == 1, out.getvalue()
    counts = json.loads(lines[0])
    assert isinstance(counts, dict)
    return counts


def tables_in_public() -> set[str]:
    with connection.cursor() as cursor:
        # pg_tables lists every table; information_schema.tables hides the
        # ones the current role has no privilege on, which would hide a
        # table the app role can't read from this very test.
        cursor.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
        return {f"public.{name}" for (name,) in cursor.fetchall()}


def count_of(table: str) -> int:
    schema, name = table.split(".")
    with connection.cursor() as cursor:
        cursor.execute(
            sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(schema, name))
        )
        row = cursor.fetchone()
    assert row is not None
    return int(row[0])


@pytest.fixture
def probe_table() -> Iterator[str]:
    """A table no migration made, with two rows; dropped afterwards."""
    with connection.cursor() as cursor:
        cursor.execute(f"CREATE TABLE public.{PROBE} (id integer)")
        cursor.execute(f"INSERT INTO public.{PROBE} VALUES (1), (2)")  # noqa: S608 (a constant)
    try:
        yield f"public.{PROBE}"
    finally:
        with connection.cursor() as cursor:
            cursor.execute(f"DROP TABLE IF EXISTS public.{PROBE}")


def test_every_table_in_public_is_listed() -> None:
    assert set(table_counts()) == tables_in_public()


def test_each_count_is_exact() -> None:
    counts = table_counts()

    assert counts == {table: count_of(table) for table in counts}
    assert counts["public.django_migrations"] > 0


def test_a_table_added_since_is_listed_with_its_rows(probe_table: str) -> None:
    assert table_counts()[probe_table] == 2


def test_the_counts_are_read_in_one_read_only_moment() -> None:
    with CaptureQueriesContext(connection) as queries:
        table_counts()

    statements = " ".join(query["sql"].upper() for query in queries)
    assert "REPEATABLE READ" in statements
    assert "READ ONLY" in statements
    for query in queries:
        first_word = query["sql"].lstrip().split(None, 1)[0].upper()
        assert first_word not in {"INSERT", "UPDATE", "DELETE", "CREATE", "DROP"}


def test_the_app_role_can_count_every_table(as_app_user: None) -> None:
    counts = table_counts()

    assert set(counts) == tables_in_public()


def test_the_command_and_the_scratch_count_run_the_same_sql() -> None:
    """The backup counts its scratch restore through psql with this text
    (design §6.1), so source and restore are counted the same way."""
    assert "count(" in backup_steps.TABLE_COUNTS_SQL.lower()
    assert cucumber_table_counts.TABLE_COUNTS_SQL == backup_steps.TABLE_COUNTS_SQL


def test_the_sql_alone_gives_the_same_counts_as_the_command() -> None:
    with connection.cursor() as cursor:
        cursor.execute(backup_steps.TABLE_COUNTS_SQL)
        row = cursor.fetchone()
    assert row is not None

    assert backup_steps.parse_table_counts(str(row[0])) == table_counts()
