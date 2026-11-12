"""A sale, and a reason for every Contamination and Out (U1.4a design §3.1).

- `Action.SALE`; `sale_channel` (a key into `sale_channels`) and `order_id`,
  both nullable, with their checks: set on a sale and on nothing else, an
  order ID of 1 to 60 characters with no space at either end, no reason on a
  sale, and the sale's shape (units out).
- `event_reason_required` also covers Contamination and Out (AC3).

Forward refuses first, naming how many and which ids, if a Contamination or
Out has no reason: it never changes data, and voiding one wouldn't help (the
check is on every row, and a voided row stays). An UPDATE is blocked too, even
for the owner, by `events_append_only`; the way through is the runbook in
`BACKFILL` below, which edits history and needs the Owner's say-so (G4 H1).
Undo refuses first while any
`sale` exists, naming the count. Both wait at most 5 s for a lock.
"""

import django.db.models.deletion
import django.db.models.functions.text
import django.db.models.lookups
from django.apps.registry import Apps
from django.conf import settings
from django.db import migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor

LOCK_TIMEOUT = "SET LOCAL lock_timeout = '5s';"
# Both need a reason from now on.
NEED_REASON = ["contamination", "out"]


# Run as the table owner, only once the Owner has agreed to the edit. One
# transaction, so the trigger is never left off. Use `<list>_unknown` for a
# Contamination (`contamination_unknown`) and `out_other` for an Out.
BACKFILL = (
    "BEGIN; ALTER TABLE events DISABLE TRIGGER events_append_only;"
    " UPDATE events SET reason_code = 'contamination_unknown'"
    " WHERE action = 'contamination' AND reason_code IS NULL;"
    " UPDATE events SET reason_code = 'out_other'"
    " WHERE action = 'out' AND reason_code IS NULL;"
    " SET CONSTRAINTS ALL IMMEDIATE;"  # a pending FK check blocks the ALTER below
    " ALTER TABLE events ENABLE TRIGGER events_append_only; COMMIT;"
)


def refuse_reasonless(apps: Apps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    """Stop with the rows named, not with a bare constraint error."""
    ids = list(
        apps.get_model("events", "Event")
        .objects.filter(action__in=NEED_REASON, reason__isnull=True)
        .order_by("id")
        .values_list("id", flat=True)
    )
    if ids:
        raise RuntimeError(
            f"{len(ids)} Contamination or Out events have no reason (ids"
            f" {', '.join(map(str, ids))}). Every one now needs a reason, and"
            " voiding doesn't help. An UPDATE is blocked by events_append_only"
            " even for the owner. With the Owner's agreement, run as the table"
            f" owner: {BACKFILL} Then run this migration again. Or restore a"
            " copy from before they were logged."
        )


def refuse_while_a_sale_exists(
    apps: Apps, schema_editor: BaseDatabaseSchemaEditor
) -> None:
    """Undo never drops a sale's channel and order ID."""
    count = apps.get_model("events", "Event").objects.filter(action="sale").count()
    if count:
        raise RuntimeError(
            f"{count} sale events exist. Undoing this migration would drop their"
            " channel and order ID: restore the pre-deploy copy instead."
        )


class Migration(migrations.Migration):
    dependencies = [
        ("batches", "0003_count_unit"),
        ("events", "0002_rules"),
        ("references", "0012_sale_channels_and_reasons_rows"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RunSQL(LOCK_TIMEOUT, migrations.RunSQL.noop),
        migrations.RunPython(refuse_reasonless, migrations.RunPython.noop),
        migrations.RemoveConstraint(
            model_name="event",
            name="event_action_valid",
        ),
        migrations.RemoveConstraint(
            model_name="event",
            name="event_reason_required",
        ),
        migrations.AddField(
            model_name="event",
            name="order_id",
            field=models.TextField(null=True),
        ),
        migrations.AddField(
            model_name="event",
            name="sale_channel",
            field=models.ForeignKey(
                db_column="sale_channel",
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="references.salechannel",
            ),
        ),
        migrations.AlterField(
            model_name="event",
            name="action",
            field=models.TextField(
                choices=[
                    ("intake", "Intake"),
                    ("subculture", "Subculture"),
                    ("stage_change", "Stage Change"),
                    ("count", "Count"),
                    ("contamination", "Contamination"),
                    ("split", "Split"),
                    ("quarantine", "Quarantine"),
                    ("release", "Release"),
                    ("transfer", "Transfer"),
                    ("out", "Out"),
                    ("loss", "Loss"),
                    ("close", "Close"),
                    ("correction", "Correction"),
                    ("void", "Void"),
                    ("sale", "Sale"),
                ]
            ),
        ),
        migrations.AddConstraint(
            model_name="event",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "action__in",
                        [
                            "intake",
                            "subculture",
                            "stage_change",
                            "count",
                            "contamination",
                            "split",
                            "quarantine",
                            "release",
                            "transfer",
                            "out",
                            "loss",
                            "close",
                            "correction",
                            "void",
                            "sale",
                        ],
                    )
                ),
                name="event_action_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="event",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        (
                            "action__in",
                            ("void", "correction", "loss", "contamination", "out"),
                        ),
                        _negated=True,
                    ),
                    ("reason__isnull", False),
                    _connector="OR",
                ),
                name="event_reason_required",
            ),
        ),
        migrations.AddConstraint(
            model_name="event",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("action", "sale"), ("sale_channel__isnull", False)),
                    models.Q(
                        models.Q(("action", "sale"), _negated=True),
                        ("sale_channel__isnull", True),
                    ),
                    _connector="OR",
                ),
                name="event_sale_channel",
            ),
        ),
        migrations.AddConstraint(
            model_name="event",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("action", "sale"), ("order_id__isnull", False)),
                    models.Q(
                        models.Q(("action", "sale"), _negated=True),
                        ("order_id__isnull", True),
                    ),
                    _connector="OR",
                ),
                name="event_sale_order_id",
            ),
        ),
        migrations.AddConstraint(
            model_name="event",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("order_id__isnull", True),
                    models.Q(
                        django.db.models.lookups.Exact(
                            models.F("order_id"),
                            django.db.models.functions.text.Trim("order_id"),
                        ),
                        django.db.models.lookups.GreaterThanOrEqual(
                            django.db.models.functions.text.Length("order_id"), 1
                        ),
                        django.db.models.lookups.LessThanOrEqual(
                            django.db.models.functions.text.Length("order_id"), 60
                        ),
                    ),
                    _connector="OR",
                ),
                name="event_order_id_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="event",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("action", "sale"), _negated=True),
                    ("reason__isnull", True),
                    _connector="OR",
                ),
                name="event_sale_no_reason",
            ),
        ),
        migrations.AddConstraint(
            model_name="event",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("action", "sale"), _negated=True),
                    models.Q(("qty_in", 0), ("qty_out__gt", 0)),
                    _connector="OR",
                ),
                name="event_sale_shape",
            ),
        ),
        # Undo runs these last two first: the timeout, then the refusal,
        # before any check or column is dropped.
        migrations.RunPython(migrations.RunPython.noop, refuse_while_a_sale_exists),
        migrations.RunSQL(migrations.RunSQL.noop, LOCK_TIMEOUT),
    ]
