"""`manage.py cucumber_table_counts`: rows in every table, for the restore check.

Prints one line of JSON (U0.11 design §6.1):

    {"public.batches": 10030, "public.events": 214876, ...}

Every table in the `public` schema, counted in one read-only REPEATABLE READ
transaction, so the numbers belong together. Writes nothing; runs as the
app's role.
"""

from typing import Any

from django.core.management.base import BaseCommand
from django.db import connection, transaction

from scripts.backup_steps import TABLE_COUNTS_SQL

# Re-exported so the tests can show the command and the scratch count share it.
__all__ = ["TABLE_COUNTS_SQL", "Command"]


class Command(BaseCommand):
    help = "Print, as JSON, the number of rows in every table."

    def handle(self, *args: Any, **options: Any) -> None:
        with transaction.atomic(), connection.cursor() as cursor:
            # Must be the transaction's first statement.
            cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            cursor.execute(TABLE_COUNTS_SQL)
            row = cursor.fetchone()
        self.stdout.write(row[0] if row and row[0] else "{}")
