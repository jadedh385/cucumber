"""What a batch counts, and the vessel it is in (U1.3 design §7).

Forward, in this order: the three columns (empty), a fill for rows that
exist (test copies only; production has none), the columns made required, the
three checks, and the two triggers (a count unit never changes; a seed lot
stays at `S0`). The fill is made as System, as references 0008 does, since the
`batches` audit trigger needs a person named.

Undo refuses first, naming the count, if any batch holds something the fill
wouldn't give back (another unit, a container other than `jar`, an estimate);
it never changes data. Both ways wait at most 5 s for the lock on `batches`.
"""

import django.db.models.deletion
from django.apps.registry import Apps
from django.db import connection, migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor

from cucumber.core import db_rules
from cucumber.references.fixed import SEED_STAGE, CountUnit

LOCK_TIMEOUT = "SET LOCAL lock_timeout = '5s';"
# core.audit.SYSTEM_USERNAME; a migration doesn't import app code.
SYSTEM_USERNAME = "system@cucumber.invalid"
FILL_CONTAINER = "jar"
FILL_UNIT = "CASE WHEN stage_code = %s THEN 'mg' ELSE 'plant' END"

FILL_SQL = (
    f"UPDATE batches SET count_unit = {FILL_UNIT}, container_type_code = %s"  # noqa: S608 (constants)
    " WHERE count_unit IS NULL"
)
NOT_THE_FILL_SQL = (
    f"SELECT count(*) FROM batches WHERE count_unit <> {FILL_UNIT}"  # noqa: S608 (constants)
    " OR container_type_code <> %s OR plants_per_vessel IS NOT NULL"
)


def fill_rows(apps: Apps, schema_editor: BaseDatabaseSchemaEditor | None) -> None:
    """Give every existing batch the unit and container the fill says."""
    database = schema_editor.connection if schema_editor else connection
    with database.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM batches WHERE count_unit IS NULL")
        row = cursor.fetchone()
        if not row or not row[0]:
            return
        cursor.execute("SELECT 1 FROM auth_user WHERE username = %s", [SYSTEM_USERNAME])
        if cursor.fetchone() is None:
            raise RuntimeError(
                f"The System account ({SYSTEM_USERNAME}) is missing, so this"
                " migration can't say who filled the batches. Restore the"
                " account, then run it again."
            )
        cursor.execute(db_rules.AS_SYSTEM_SQL)
        cursor.execute(FILL_SQL, [SEED_STAGE, FILL_CONTAINER])


def refuse_if_not_the_fill(
    apps: Apps, schema_editor: BaseDatabaseSchemaEditor | None
) -> None:
    """Stop with the count named, before anything is dropped."""
    database = schema_editor.connection if schema_editor else connection
    with database.cursor() as cursor:
        # Held from the check to the drops, so a batch saved meanwhile is counted.
        cursor.execute("LOCK TABLE batches IN ACCESS EXCLUSIVE MODE")
        cursor.execute(NOT_THE_FILL_SQL, [SEED_STAGE, FILL_CONTAINER])
        row = cursor.fetchone()
    count = row[0] if row else 0
    if count:
        raise RuntimeError(
            f"{count} batch(es) hold a count unit, container or estimate that"
            " the older table can't keep. Restore the copy from before this"
            " migration instead of undoing it."
        )


class Migration(migrations.Migration):
    dependencies = [
        ("batches", "0002_rules"),
        ("references", "0009_label_rules"),
    ]

    operations = [
        migrations.RunSQL(LOCK_TIMEOUT, migrations.RunSQL.noop),
        migrations.AddField(
            model_name="batch",
            name="count_unit",
            field=models.TextField(choices=CountUnit.choices, null=True),
        ),
        migrations.AddField(
            model_name="batch",
            name="container_type",
            field=models.ForeignKey(
                db_column="container_type_code",
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="references.containertype",
            ),
        ),
        migrations.AddField(
            model_name="batch",
            name="plants_per_vessel",
            field=models.IntegerField(null=True),
        ),
        migrations.RunPython(fill_rows, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="batch",
            name="count_unit",
            field=models.TextField(choices=CountUnit.choices),
        ),
        migrations.AlterField(
            model_name="batch",
            name="container_type",
            field=models.ForeignKey(
                db_column="container_type_code",
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="references.containertype",
            ),
        ),
        migrations.AddConstraint(
            model_name="batch",
            constraint=models.CheckConstraint(
                condition=models.Q(("count_unit__in", CountUnit.values)),
                name="batch_count_unit_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="batch",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("plants_per_vessel__isnull", True),
                    models.Q(("count_unit", "vessel"), ("plants_per_vessel__gte", 1)),
                    _connector="OR",
                ),
                name="batch_estimate_vessel_only",
            ),
        ),
        migrations.AddConstraint(
            model_name="batch",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("stage", SEED_STAGE), _negated=True),
                    ("count_unit__in", ["mg", "seed"]),
                    _connector="OR",
                ),
                name="batch_seed_lot_unit",
            ),
        ),
        *(
            migrations.RunSQL(rule.forward, rule.reverse)
            for name, body in db_rules.BATCH_UNIT_FUNCTIONS.items()
            for rule in (
                db_rules.audit_function(name, body),
                db_rules.batch_unit_trigger(name),
            )
        ),
        # Last, so the undo checks before it drops anything.
        migrations.RunPython(migrations.RunPython.noop, refuse_if_not_the_fill),
        migrations.RunSQL(migrations.RunSQL.noop, LOCK_TIMEOUT),
    ]
