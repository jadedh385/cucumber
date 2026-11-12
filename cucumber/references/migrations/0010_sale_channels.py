"""The sale channel list and the two new reason lists (U1.4a design §3.2).

- `sale_channels`: a code in small letters (`shopify`) and a label, the same
  shape as `container_types` (Q5 b). Its protection is `0011`, its rows `0012`.
- `reasons_applies_to_valid` also allows `contamination` and `out` (F1).
- `sale_channels_label_chars`: the `0009` check, SQL only.

It waits at most 5 s for a lock, both ways. Undo drops the checks and the
table, and narrows the reason list check again; `0012`'s undo has removed
the rows by then, and refuses while one is used.
"""

import importlib

import django.db.models.functions.text
import django.db.models.lookups
from django.db import migrations, models

LOCK_TIMEOUT = "SET LOCAL lock_timeout = '5s';"
# 0009 holds the one copy of the hidden-character class.
HIDDEN_CLASS = importlib.import_module(
    "cucumber.references.migrations.0009_label_rules"
).HIDDEN_CLASS


class Migration(migrations.Migration):
    dependencies = [
        ("references", "0009_label_rules"),
    ]

    operations = [
        migrations.RunSQL(LOCK_TIMEOUT, migrations.RunSQL.noop),
        migrations.CreateModel(
            name="SaleChannel",
            fields=[
                ("code", models.TextField(primary_key=True, serialize=False)),
                ("label", models.TextField()),
                ("active", models.BooleanField(db_default=True)),
            ],
            options={
                "db_table": "sale_channels",
            },
        ),
        migrations.RemoveConstraint(
            model_name="reason",
            name="reasons_applies_to_valid",
        ),
        migrations.AlterField(
            model_name="reason",
            name="applies_to",
            field=models.TextField(
                choices=[
                    ("void", "Void"),
                    ("correction", "Correction"),
                    ("loss", "Loss"),
                    ("retire", "Retire"),
                    ("archive", "Archive"),
                    ("deactivate", "Deactivate"),
                    ("contamination", "Contamination"),
                    ("out", "Out"),
                ]
            ),
        ),
        migrations.AddConstraint(
            model_name="reason",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "applies_to__in",
                        [
                            "void",
                            "correction",
                            "loss",
                            "retire",
                            "archive",
                            "deactivate",
                            "contamination",
                            "out",
                        ],
                    )
                ),
                name="reasons_applies_to_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="salechannel",
            constraint=models.CheckConstraint(
                condition=models.Q(("code__regex", "^[a-z][a-z0-9_]{1,31}$")),
                name="sale_channels_code_format",
            ),
        ),
        migrations.AddConstraint(
            model_name="salechannel",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    django.db.models.lookups.Exact(
                        models.F("label"), django.db.models.functions.text.Trim("label")
                    ),
                    models.Q(("label", ""), _negated=True),
                    django.db.models.lookups.LessThanOrEqual(
                        django.db.models.functions.text.Length("label"), 100
                    ),
                ),
                name="sale_channels_label_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="salechannel",
            constraint=models.UniqueConstraint(
                django.db.models.functions.text.Lower("label"),
                name="sale_channels_label_unique",
            ),
        ),
        migrations.RunSQL(
            "ALTER TABLE sale_channels ADD CONSTRAINT sale_channels_label_chars"
            " CHECK (label IS NFC NORMALIZED"
            f" AND label !~ '[{HIDDEN_CLASS}]');",
            "ALTER TABLE sale_channels DROP CONSTRAINT sale_channels_label_chars;",
        ),
        # Last, so the undo sets it before it drops anything.
        migrations.RunSQL(migrations.RunSQL.noop, LOCK_TIMEOUT),
    ]
