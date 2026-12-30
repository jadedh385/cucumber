"""Reservations and their releases, and the off switch (U5.7 design §3).

Append-only and audited; ids come from the events' sequence, so the three share
one order (F1). The flag is made off (Q5). Undo refuses while a row exists or
the flag is on.
"""

import django.db.models.deletion
import django.db.models.functions.text
import django.db.models.lookups
from django.apps.registry import Apps
from django.conf import settings
from django.db import connection, migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor

import cucumber.core.expressions
from cucumber.core import db_rules
from cucumber.core.management.commands.cucumber_flag import ALWAYS_OFF

LOCK_TIMEOUT = "SET LOCAL lock_timeout = '5s';"
FLAG = "reservations"
TABLES = db_rules.U57_TABLES
RULES = [
    *(db_rules.id_from_event_ids(table) for table in TABLES),
    *(db_rules.append_only(table) for table in TABLES),
    *(db_rules.audit(spec) for spec in db_rules.U57_AUDITED),
    *(db_rules.truncate_noticed(table) for table in TABLES),
    *(
        db_rules.Sql(
            forward=f"GRANT SELECT, INSERT ON {table} TO cucumber_app;",
            reverse=f"REVOKE SELECT, INSERT ON {table} FROM cucumber_app;",
        )
        for table in TABLES
    ),
]


def add_flag(apps: Apps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    with connection.cursor() as cursor:
        cursor.execute(db_rules.AS_SYSTEM_SQL)
    flag = apps.get_model("waffle", "Flag")
    flag.objects.get_or_create(name=FLAG, defaults={"everyone": False, **ALWAYS_OFF})


def undo(apps: Apps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    with connection.cursor() as cursor:
        cursor.execute(f"LOCK TABLE {', '.join(TABLES)} IN ACCESS EXCLUSIVE MODE")
        cursor.execute("SELECT EXISTS (SELECT 1 FROM reservations)")
        row = cursor.fetchone()
        if row and row[0]:
            raise RuntimeError("reservations holds rows; it is not dropped.")
        cursor.execute(db_rules.AS_SYSTEM_SQL)
    flag = apps.get_model("waffle", "Flag").objects.filter(name=FLAG).first()
    if flag is None:
        return
    if flag.everyone or flag.groups.exists():
        raise RuntimeError(
            f"The {FLAG} flag is on: run `cucumber_flag {FLAG} off`, then undo again."
        )
    flag.groups.clear()
    flag.delete()


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ("events", "0004_subculture_no_units"),
        ("core", "0007_id_sequences"),
        ("accounts", "0007_system_account"),
        ("waffle", "0004_update_everyone_nullbooleanfield"),
        ("plants", "0008_remove_plants_add_flag"),
        ("references", "0014_media_list_rules"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RunSQL(LOCK_TIMEOUT, migrations.RunSQL.noop),
        migrations.CreateModel(
            name="Reservation",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                ("quantity", models.IntegerField()),
                ("order_id", models.TextField()),
                (
                    "recorded_at",
                    models.DateTimeField(
                        db_default=cucumber.core.expressions.TransactionNow()
                    ),
                ),
                (
                    "operation",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="events.operation",
                    ),
                ),
                (
                    "plant",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="plants.plant",
                    ),
                ),
                (
                    "recorded_by",
                    models.ForeignKey(
                        db_column="recorded_by",
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "sale_channel",
                    models.ForeignKey(
                        db_column="sale_channel",
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="references.salechannel",
                    ),
                ),
            ],
            options={
                "db_table": "reservations",
            },
        ),
        migrations.CreateModel(
            name="ReservationRelease",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                ("quantity", models.IntegerField()),
                (
                    "reason",
                    models.TextField(
                        choices=[("cancelled", "Cancelled"), ("reduced", "Reduced")]
                    ),
                ),
                (
                    "recorded_at",
                    models.DateTimeField(
                        db_default=cucumber.core.expressions.TransactionNow()
                    ),
                ),
                (
                    "operation",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="events.operation",
                    ),
                ),
                (
                    "recorded_by",
                    models.ForeignKey(
                        db_column="recorded_by",
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "reservation",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="reservations.reservation",
                    ),
                ),
            ],
            options={
                "db_table": "reservation_releases",
            },
        ),
        migrations.AddConstraint(
            model_name="reservation",
            constraint=models.CheckConstraint(
                condition=models.Q(("quantity__gt", 0)),
                name="reservation_quantity_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="reservation",
            constraint=models.CheckConstraint(
                condition=models.Q(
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
                name="reservation_order_id_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="reservationrelease",
            constraint=models.CheckConstraint(
                condition=models.Q(("quantity__gt", 0)), name="release_quantity_valid"
            ),
        ),
        migrations.AddConstraint(
            model_name="reservationrelease",
            constraint=models.CheckConstraint(
                condition=models.Q(("reason__in", ["cancelled", "reduced"])),
                name="release_reason_valid",
            ),
        ),
        *(migrations.RunSQL(rule.forward, rule.reverse) for rule in RULES),
        # Last, so the undo refuses before it drops anything.
        migrations.RunPython(add_flag, undo),
        migrations.RunSQL(migrations.RunSQL.noop, LOCK_TIMEOUT),
    ]
