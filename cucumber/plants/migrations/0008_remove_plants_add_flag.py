"""Remove the `plants_add` flag: plants are added in Cucumber for good (U1.10b).

The V.2 history is loaded and the V.2 sheets are read-only, so adding plants is
no longer switched. The flag is deleted whether it is on or off, naming System
(`via = 'migration'`) so the delete is audited. The undo does nothing: code
from before this release reads a missing flag as off, and writing a row here
would stop `core 0006` from being undone (it refuses once `audit_log` has rows).
"""

from importlib import import_module

from django.apps.registry import Apps
from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor

step_0005 = import_module("cucumber.plants.migrations.0005_plants_add_flag")


def remove_flag(apps: Apps, schema_editor: BaseDatabaseSchemaEditor | None) -> None:
    flag = apps.get_model("waffle", "Flag").objects.filter(name=step_0005.FLAG).first()
    if flag is None:
        return
    step_0005.as_system()
    flag.groups.clear()  # no database cascade: the group rows go first
    flag.delete()


class Migration(migrations.Migration):
    dependencies = [("plants", "0007_purchase_link_rule")]

    operations = [migrations.RunPython(remove_flag, migrations.RunPython.noop)]
