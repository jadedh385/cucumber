"""The `plants_add` flag, off for everyone (U1.1 design §8).

Waffle's defaults are set in Python and `superusers` defaults to on, so every
switch is set here. The insert is named as System (`via = 'migration'`), so it
has its audit row. The undo deletes the flag's group rows first (no database
cascade), then the flag, which the `waffle_flag` delete trigger audits. It refuses while
the flag is on, as `core.0004` does when tables hold data.
"""

from django.apps.registry import Apps
from django.db import connection, migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor

from cucumber.core import db_rules
from cucumber.core.audit import SYSTEM_USERNAME
from cucumber.core.management.commands.cucumber_flag import ALWAYS_OFF

FLAG = "plants_add"


def as_system() -> None:
    """Name System for every audit row from here on, or stop naming it."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1 FROM auth_user WHERE username = %s", [SYSTEM_USERNAME])
        if cursor.fetchone() is None:
            raise RuntimeError(
                f"The System account ({SYSTEM_USERNAME}) is missing, so this"
                " migration can't say who made its changes. Run accounts 0007 or"
                " restore the account, then run it again."
            )
        cursor.execute(db_rules.AS_SYSTEM_SQL)


def add_flag(apps: Apps, schema_editor: BaseDatabaseSchemaEditor | None) -> None:
    as_system()
    flag = apps.get_model("waffle", "Flag")
    # A flag that is already there was set by a person: keep it as it is.
    flag.objects.get_or_create(name=FLAG, defaults={"everyone": False, **ALWAYS_OFF})


def remove_flag(apps: Apps, schema_editor: BaseDatabaseSchemaEditor | None) -> None:
    flag = apps.get_model("waffle", "Flag").objects.filter(name=FLAG).first()
    if flag is None:
        return
    if flag.everyone or flag.groups.exists():
        raise RuntimeError(
            f"Refusing to undo plants 0005: the {FLAG} flag is switched on, and"
            " undoing would delete that setting. Switch it off with"
            f" `cucumber_flag {FLAG} off`, then run the undo again."
        )
    as_system()
    flag.groups.clear()
    flag.delete()


class Migration(migrations.Migration):
    dependencies = [
        ("plants", "0004_trigram"),
        ("waffle", "0004_update_everyone_nullbooleanfield"),
        ("accounts", "0007_system_account"),
        ("core", "0006_audit_trail"),
    ]

    operations = [migrations.RunPython(add_flag, remove_flag)]
