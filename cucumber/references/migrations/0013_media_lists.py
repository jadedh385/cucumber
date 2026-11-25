"""The two media lists: components and units (U3.4a design §3.2).

Shaped like `sale_channels` (0010): a key and a label, the label unique in any
letter case, and the `0009` hidden-character check in SQL. A worker's key is
made from the label (F7) and must fit `^[a-z][a-z0-9_]{1,31}$`. No row is
inserted (spec Q6); the protection is `0014`.

It waits at most 5 s for a lock, both ways. Undo refuses while a table holds a
row (the data is the history), then drops the checks and the tables.
"""

import importlib

import django.db.models.functions.text
import django.db.models.lookups
from django.db import migrations, models
from django.db.migrations.operations.base import Operation

LOCK_TIMEOUT = "SET LOCAL lock_timeout = '5s';"
# 0009 holds the one copy of the hidden-character class.
HIDDEN_CLASS = importlib.import_module(
    "cucumber.references.migrations.0009_label_rules"
).HIDDEN_CLASS


def refuse_while_rows(apps, schema_editor):  # noqa: ARG001 (Django's signature)
    """Undo: the lists hold items, and dropping them is no undo. Locked first,
    so an add in progress is waited for, then seen."""
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(
            "LOCK TABLE media_components, media_units IN ACCESS EXCLUSIVE MODE"
        )
    for table in ("media_components", "media_units"):
        with schema_editor.connection.cursor() as cursor:
            cursor.execute(f"SELECT EXISTS (SELECT 1 FROM {table})")  # noqa: S608
            if cursor.fetchone()[0]:
                raise RuntimeError(f"{table} holds items; it is not dropped.")


def list_operations(table: str, model: str) -> list[Operation]:
    return [
        migrations.CreateModel(
            name=model,
            fields=[
                ("code", models.TextField(primary_key=True, serialize=False)),
                ("label", models.TextField()),
                ("active", models.BooleanField(db_default=True)),
            ],
            options={"db_table": table},
        ),
        migrations.AddConstraint(
            model_name=model.lower(),
            constraint=models.CheckConstraint(
                condition=models.Q(("code__regex", "^[a-z][a-z0-9_]{1,31}$")),
                name=f"{table}_code_format",
            ),
        ),
        migrations.AddConstraint(
            model_name=model.lower(),
            constraint=models.CheckConstraint(
                condition=models.Q(
                    django.db.models.lookups.Exact(
                        models.F("label"),
                        django.db.models.functions.text.Trim("label"),
                    ),
                    models.Q(("label", ""), _negated=True),
                    django.db.models.lookups.LessThanOrEqual(
                        django.db.models.functions.text.Length("label"), 100
                    ),
                ),
                name=f"{table}_label_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name=model.lower(),
            constraint=models.UniqueConstraint(
                django.db.models.functions.text.Lower("label"),
                name=f"{table}_label_unique",
            ),
        ),
        migrations.RunSQL(
            f"ALTER TABLE {table} ADD CONSTRAINT {table}_label_chars"
            " CHECK (label IS NFC NORMALIZED"
            f" AND label !~ '[{HIDDEN_CLASS}]');",
            f"ALTER TABLE {table} DROP CONSTRAINT {table}_label_chars;",
        ),
    ]


class Migration(migrations.Migration):
    dependencies = [
        ("references", "0012_sale_channels_and_reasons_rows"),
    ]

    operations = [
        migrations.RunSQL(LOCK_TIMEOUT, migrations.RunSQL.noop),
        *list_operations("media_components", "MediaComponent"),
        *list_operations("media_units", "MediaUnit"),
        # Last, so the undo refuses before it drops anything.
        migrations.RunPython(migrations.RunPython.noop, refuse_while_rows),
        migrations.RunSQL(migrations.RunSQL.noop, LOCK_TIMEOUT),
    ]
