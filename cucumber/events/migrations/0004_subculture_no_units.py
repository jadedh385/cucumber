"""A Subculture may take 0 units out: cuttings (U5.11 design §3).

Forward only loosens `event_subculture_shape`, so no stored row changes.
Adding it scans `events` under an exclusive lock: stop the app first.
Undo refuses while any Subculture with 0 out exists, naming the count, a
voided one too: its row stays, and the old rule would reject it.
"""

from django.apps.registry import Apps
from django.db import migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor

LOCK_TIMEOUT = "SET LOCAL lock_timeout = '5s';"


def refuse_while_cuttings_exist(
    apps: Apps, schema_editor: BaseDatabaseSchemaEditor
) -> None:
    events = apps.get_model("events", "Event").objects
    count = events.filter(action="subculture", qty_out=0).count()
    if count:
        raise RuntimeError(
            f"{count} subculture events with no units taken exist, and the old"
            " rule would reject them: go back to the old code only and keep"
            " this migration."
        )


class Migration(migrations.Migration):
    dependencies = [("events", "0003_sale")]

    operations = [
        migrations.RunSQL(LOCK_TIMEOUT, migrations.RunSQL.noop),
        migrations.RemoveConstraint(
            model_name="event",
            name="event_subculture_shape",
        ),
        migrations.AddConstraint(
            model_name="event",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("action", "subculture"), _negated=True),
                    ("qty_in", 0),
                    _connector="OR",
                ),
                name="event_subculture_shape",
            ),
        ),
        # Undo runs these last two first: the timeout, then the refusal.
        migrations.RunPython(migrations.RunPython.noop, refuse_while_cuttings_exist),
        migrations.RunSQL(migrations.RunSQL.noop, LOCK_TIMEOUT),
    ]
