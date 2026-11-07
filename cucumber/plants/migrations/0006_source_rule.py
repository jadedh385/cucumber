"""A Retired or Voided plant may have no source (U1.2 design §7, Q3).

A Candidate registered without a source can then be retired or voided.
Collection and Portfolio still need one. The forward check is looser, so
every row meets it. Undo puts the stricter check back, which is refused
while a Retired or Voided plant has no source; it never changes data.
Both ways wait at most 5 s for the lock on `plants`, as 0003 does.
"""

from django.apps.registry import Apps
from django.db import migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor

LOCK_TIMEOUT = "SET LOCAL lock_timeout = '5s';"


def refuse_if_sourceless(
    apps: Apps, schema_editor: BaseDatabaseSchemaEditor | None
) -> None:
    """Stop with the count named, not with a bare constraint error."""
    plants = apps.get_model("plants", "Plant").objects
    count = plants.filter(status__in=["retired", "voided"], source__isnull=True).count()
    if count:
        raise RuntimeError(
            f"{count} Retired or Voided plant(s) have no source, which the older"
            " rule refuses. Give those plants a source before undoing this"
            " migration."
        )


class Migration(migrations.Migration):
    dependencies = [("plants", "0005_plants_add_flag")]

    operations = [
        migrations.RunSQL(LOCK_TIMEOUT, migrations.RunSQL.noop),
        migrations.RemoveConstraint(model_name="plant", name="plant_source_required"),
        migrations.AddConstraint(
            model_name="plant",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("status__in", ["candidate", "retired", "voided"]),
                    ("source__isnull", False),
                    _connector="OR",
                ),
                name="plant_source_required",
            ),
        ),
        # Last, so the undo checks before it changes anything (and sets the
        # lock timeout first of all, as 0003 does).
        migrations.RunPython(migrations.RunPython.noop, refuse_if_sourceless),
        migrations.RunSQL(migrations.RunSQL.noop, LOCK_TIMEOUT),
    ]
