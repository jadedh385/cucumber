"""pg_trgm, for the plant search and the duplicate check (U1.1 design §7, §8).

Run by `cucumber_owner` (pg_trgm is a trusted extension). Nothing depends on
it, so the undo may drop it, but only when this migration made it: Django's
own reverse would drop one that was already there, or fail on a copy restored
with `--no-owner`. The marker is the extension's comment, which the undo reads
back (review F9). A refusal to drop is a warning, not a failure.
"""

import logging

from django.apps.registry import Apps
from django.db import DatabaseError, migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor

logger = logging.getLogger(__name__)

MARKER = "created by plants.0004_trigram"


def create_trigram(apps: Apps, schema_editor: BaseDatabaseSchemaEditor | None) -> None:
    if schema_editor is None:
        return
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("SELECT 1 FROM pg_extension WHERE extname = 'pg_trgm'")
        if cursor.fetchone() is not None:
            return
        cursor.execute("CREATE EXTENSION pg_trgm")
        # The marker is the whole comment: the undo asks for exactly this.
        cursor.execute(f"COMMENT ON EXTENSION pg_trgm IS '{MARKER}'")  # noqa: S608


def drop_trigram(apps: Apps, schema_editor: BaseDatabaseSchemaEditor | None) -> None:
    if schema_editor is None:
        return
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(
            "SELECT obj_description(oid, 'pg_extension') = %s"
            " FROM pg_extension WHERE extname = 'pg_trgm'",
            [MARKER],
        )
        row = cursor.fetchone()
        if row is None or not row[0]:
            return  # not there, or there before this migration: leave it
        try:
            cursor.execute("SAVEPOINT drop_trigram")
            cursor.execute("DROP EXTENSION pg_trgm")
        except DatabaseError:
            cursor.execute("ROLLBACK TO SAVEPOINT drop_trigram")
            logger.warning("plants.0004 undo: pg_trgm could not be dropped; left in")


class Migration(migrations.Migration):
    dependencies = [("plants", "0003_sku_grows")]

    operations = [migrations.RunPython(create_trigram, drop_trigram)]
