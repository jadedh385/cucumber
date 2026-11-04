"""`manage.py cucumber_table_counts`: rows in every table, for the restore check.

Prints one line of JSON (U0.11 design §6.1):

    {"public.batches": 10030, "public.events": 214876, ...}

Every table in the `public` schema, counted in one read-only REPEATABLE READ
transaction, so the numbers belong together. Writes nothing; runs as the
app's role.
"""

from typing import Any

from django.core.management.base import BaseCommand

TABLE_COUNTS_SQL = ""  # the same text as scripts.backup_steps.TABLE_COUNTS_SQL


class Command(BaseCommand):
    help = "Print, as JSON, the number of rows in every table."

    def handle(self, *args: Any, **options: Any) -> None:
        raise NotImplementedError("U0.11 G3")
