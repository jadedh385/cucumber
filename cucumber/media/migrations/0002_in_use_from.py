"""The "in use from" date on every recipe version (U3.4b design §3.1, §3.3).

All in one transaction: lock the table, add the column, fill each version with
its Bangkok save date, then make it required and put the 7-day window and the
new in-order rule on it. The fill switches off the append-only protection alone,
as `references 0008` does; the audit trigger records one `update` row per
version, by System.

Undo refuses, first, while a version holds a date the save time can't give back.
"""

from django.apps.registry import Apps
from django.db import connection, migrations, models, transaction
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.backends.utils import CursorWrapper

from cucumber.core import db_rules

# core.audit.SYSTEM_USERNAME; a migration doesn't import app code.
SYSTEM_USERNAME = "system@cucumber.invalid"
LOCK_TIMEOUT = "SET LOCAL lock_timeout = '5s';"
VERSIONS = db_rules.U34_VERSIONS
APPEND_ONLY = f"{VERSIONS}_append_only"
WINDOW = f"{VERSIONS}_in_use_window"
# The Bangkok date a version was saved: the fill, the window and the undo.
SAVED_ON = "(created_at AT TIME ZONE 'Asia/Bangkok')::date"
LOCK = f"LOCK TABLE {VERSIONS} IN ACCESS EXCLUSIVE MODE"


def cursor_for(schema_editor: BaseDatabaseSchemaEditor | None) -> CursorWrapper:
    database = schema_editor.connection if schema_editor else connection
    return database.cursor()


def as_system(cursor: CursorWrapper) -> None:
    cursor.execute("SELECT 1 FROM auth_user WHERE username = %s", [SYSTEM_USERNAME])
    if cursor.fetchone() is None:
        raise RuntimeError(
            f"The System account ({SYSTEM_USERNAME}) is missing, so this"
            " migration can't say who made its changes. Run accounts 0007 or"
            " restore the account, then run it again."
        )
    cursor.execute(db_rules.AS_SYSTEM_SQL)


def check_protections_on(cursor: CursorWrapper) -> None:
    cursor.execute(
        "SELECT tgname FROM pg_trigger WHERE tgrelid = %s::regclass"
        " AND NOT tgisinternal AND tgenabled <> 'O' ORDER BY tgname",
        [f"public.{VERSIONS}"],
    )
    off = [str(row[0]) for row in cursor.fetchall()]
    if off:
        raise RuntimeError(
            f"A protection on {VERSIONS} is already off ({', '.join(off)})."
            " Switch it on, then run this migration again."
        )


def fill_saved_dates(
    apps: Apps, schema_editor: BaseDatabaseSchemaEditor | None
) -> None:
    with cursor_for(schema_editor) as cursor:
        as_system(cursor)
        check_protections_on(cursor)
        cursor.execute(f"ALTER TABLE {VERSIONS} DISABLE TRIGGER {APPEND_ONLY}")
        try:
            # A savepoint, so a failure leaves the transaction usable.
            with transaction.atomic(using=cursor.db.alias):
                cursor.execute(f"UPDATE {VERSIONS} SET in_use_from = {SAVED_ON}")  # noqa: S608 (constants)
        finally:
            cursor.execute(f"ALTER TABLE {VERSIONS} ENABLE TRIGGER {APPEND_ONLY}")


def refuse_while_dates_were_chosen(
    apps: Apps, schema_editor: BaseDatabaseSchemaEditor | None
) -> None:
    """Undo: a chosen date is history. Locked first, so a save is waited for."""
    with cursor_for(schema_editor) as cursor:
        cursor.execute(LOCK)
        cursor.execute(
            f"SELECT EXISTS (SELECT 1 FROM {VERSIONS}"  # noqa: S608 (constants)
            f" WHERE in_use_from IS DISTINCT FROM {SAVED_ON})"
        )
        row = cursor.fetchone()
        if row and row[0]:
            raise RuntimeError(
                f"{VERSIONS} holds an in-use date someone chose; the column is not"
                " dropped. Fix the problem in a new release instead: restoring the"
                " copy from before the release loses everything entered since."
            )


IN_ORDER = db_rules.replace_function(
    "cucumber_recipe_version_in_order",
    db_rules.U34_IN_ORDER_BODY,
    db_rules.U34_IN_ORDER_BODY_V1,
)


class Migration(migrations.Migration):
    dependencies = [
        ("media", "0001_recipes"),
        ("accounts", "0007_system_account"),  # System, who fills the dates
    ]

    operations = [
        migrations.RunSQL(LOCK_TIMEOUT, migrations.RunSQL.noop),
        migrations.SeparateDatabaseAndState(
            database_operations=[
                migrations.RunSQL(
                    f"{LOCK}; ALTER TABLE {VERSIONS} ADD COLUMN in_use_from date;",
                    f"ALTER TABLE {VERSIONS} DROP COLUMN in_use_from;",
                )
            ],
            state_operations=[
                migrations.AddField(
                    model_name="mediarecipeversion",
                    name="in_use_from",
                    field=models.DateField(),
                )
            ],
        ),
        migrations.RunPython(fill_saved_dates, migrations.RunPython.noop),
        migrations.RunSQL(
            f"ALTER TABLE {VERSIONS} ALTER COLUMN in_use_from SET NOT NULL;",
            f"ALTER TABLE {VERSIONS} ALTER COLUMN in_use_from DROP NOT NULL;",
        ),
        migrations.RunSQL(
            f"ALTER TABLE {VERSIONS} ADD CONSTRAINT {WINDOW} CHECK"
            f" (in_use_from <= {SAVED_ON} AND in_use_from >= {SAVED_ON} - 7);",
            f"ALTER TABLE {VERSIONS} DROP CONSTRAINT {WINDOW};",
        ),
        migrations.RunSQL(IN_ORDER.forward, IN_ORDER.reverse),
        # Last, so the undo refuses before it drops anything.
        migrations.RunPython(migrations.RunPython.noop, refuse_while_dates_were_chosen),
        migrations.RunSQL(migrations.RunSQL.noop, LOCK_TIMEOUT),
    ]
