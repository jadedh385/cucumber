"""The stricter label rules (U0.10b AC33, design §6, §7).

- `<table>_label_chars` on all five lists: the label is in NFC and holds no
  character of Unicode category Cc, Cf, Zl or Zp. SQL only (`IS NFC
  NORMALIZED` is no Django expression), so the models don't list it.
- `<table>_label_unique`: a unique index on `lower(label)`; for genera it
  replaces the exact-case `genera_name_unique` under the same name.

It first checks the server is UTF8 (`IS NFC NORMALIZED` needs it), then names
every row the new rules would refuse. It waits at most 5 s for a lock, both
ways. Undo drops the new rules and puts back the exact-case genus rule; no
row changes either way.

`HIDDEN_CLASS` was generated once from Python 3.13's `unicodedata` (Unicode
15.1) plus the eight `labels.BLANK_CHARACTERS`, and pasted here, so every
machine builds the same check; a test compares it with today's. It is written
in PostgreSQL escapes from U+0001 (text can't hold NUL): no invisible
character is in this file.
"""

from django.apps.registry import Apps
from django.db import connection, migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.backends.utils import CursorWrapper
from django.db.models.functions import Lower

LOCK_TIMEOUT = "SET LOCAL lock_timeout = '5s';"
# Above the app's 10 s, so the checks on every row can finish (U0.10a G4-11).
STATEMENT_TIMEOUT = "SET LOCAL statement_timeout = '60s';"
HIDDEN_CLASS = (
    r"\u0001-\u001F\u007F-\u009F\u00AD\u034F\u0600-\u0605\u061C\u06DD\u070F"
    r"\u0890-\u0891\u08E2\u115F-\u1160\u17B4-\u17B5\u180E\u200B-\u200F"
    r"\u2028-\u202E\u2060-\u2064\u2066-\u206F\u2800\u3164\uFEFF\uFFA0"
    r"\uFFF9-\uFFFB\U000110BD\U000110CD\U00013430-\U0001343F"
    r"\U0001BCA0-\U0001BCA3\U0001D173-\U0001D17A\U000E0001\U000E0020-\U000E007F"
)
# Each list and its label column.
LABELS = {
    "stages": "label",
    "media_codes": "label",
    "locations": "label",
    "genera": "name",
    "container_types": "label",
}


def label_chars(table: str, column: str) -> migrations.RunSQL:
    return migrations.RunSQL(
        f"ALTER TABLE {table} ADD CONSTRAINT {table}_label_chars CHECK"
        f" ({column} IS NFC NORMALIZED AND {column} !~ '[{HIDDEN_CLASS}]');",
        f"ALTER TABLE {table} DROP CONSTRAINT {table}_label_chars;",
    )


def label_unique(model: str, column: str, name: str) -> migrations.AddConstraint:
    return migrations.AddConstraint(
        model_name=model,
        constraint=models.UniqueConstraint(Lower(column), name=name),
    )


def unfit_rows(cursor: CursorWrapper, table: str, column: str) -> list[str]:
    """`table code: what is wrong` for each row the new rules would refuse."""
    cursor.execute(
        f"SELECT code, CASE"  # noqa: S608 (constants)
        f" WHEN NOT ({column} IS NFC NORMALIZED) THEN 'not in NFC'"
        f" WHEN {column} ~ %(hidden)s THEN 'a hidden or control character'"
        f" ELSE 'the same label as another in another letter case' END"
        f" FROM {table} AS row"
        f" WHERE NOT ({column} IS NFC NORMALIZED) OR {column} ~ %(hidden)s"
        f" OR (SELECT count(*) FROM {table} AS other"
        f"     WHERE lower(other.{column}) = lower(row.{column})) > 1"
        f" ORDER BY code",
        {"hidden": f"[{HIDDEN_CLASS}]"},
    )
    return [f"{table} {code}: {wrong}" for code, wrong in cursor.fetchall()]


def refuse_labels_that_dont_fit(
    apps: Apps, schema_editor: BaseDatabaseSchemaEditor | None = None
) -> None:
    """Stop with every unfit row named, not with a bare constraint error."""
    database = schema_editor.connection if schema_editor else connection
    with database.cursor() as cursor:
        cursor.execute("SHOW server_encoding")
        (encoding,) = cursor.fetchone()
        if encoding != "UTF8":
            raise RuntimeError(
                f"The database server's encoding is {encoding}; the label rules"
                " need UTF8."
            )
        unfit = [
            row
            for table, column in LABELS.items()
            for row in unfit_rows(cursor, table, column)
        ]
    if unfit:
        raise RuntimeError(
            "These labels don't fit the new rules (in NFC, no hidden or control"
            " character, not the same as another in its list in any letter"
            f" case): {'; '.join(unfit)}. Correct each with an UPDATE, then run"
            " this migration again."
        )


class Migration(migrations.Migration):
    dependencies = [("references", "0008_labels_and_seed")]

    operations = [
        migrations.RunSQL(LOCK_TIMEOUT + STATEMENT_TIMEOUT, migrations.RunSQL.noop),
        migrations.RunPython(refuse_labels_that_dont_fit, migrations.RunPython.noop),
        migrations.RemoveConstraint(model_name="genus", name="genera_name_unique"),
        label_unique("stage", "label", "stages_label_unique"),
        label_unique("mediacode", "label", "media_codes_label_unique"),
        label_unique("location", "label", "locations_label_unique"),
        label_unique("genus", "name", "genera_name_unique"),
        label_unique("containertype", "label", "container_types_label_unique"),
        *(label_chars(table, column) for table, column in LABELS.items()),
        # Last, so the undo sets it before it drops anything.
        migrations.RunSQL(migrations.RunSQL.noop, LOCK_TIMEOUT + STATEMENT_TIMEOUT),
    ]
