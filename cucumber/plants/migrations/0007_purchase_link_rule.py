"""A bought plant may join the Portfolio with no Zoho link (U1.12, D-43 a).

The forward step drops `plant_portfolio_needs_zoho_link`; every row meets
the looser rule, so no data is touched. Undo puts the check back, which is
refused while such a plant is in the Portfolio; it never changes data. In
production the way back is to deploy the previous release and leave the
database as it is (U1.12 design §3). Both ways wait at most 5 s for the lock
on `plants`, as 0003 does.
"""

from django.apps.registry import Apps
from django.db import migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor

LOCK_TIMEOUT = "SET LOCAL lock_timeout = '5s';"


def refuse_if_unlinked_in_portfolio(
    apps: Apps, schema_editor: BaseDatabaseSchemaEditor | None
) -> None:
    """Stop with the count named, not with a bare constraint error."""
    plants = apps.get_model("plants", "Plant").objects
    count = (
        plants.filter(status="portfolio", source="purchase")
        .filter(models.Q(vendor__isnull=True) | models.Q(zoho_ref__isnull=True))
        .count()
    )
    if count:
        raise RuntimeError(
            f"{count} bought Portfolio plant(s) have no vendor or Zoho reference,"
            " which the older rule refuses. Leave the database as it is and deploy"
            " the previous release instead (U1.12 design §3)."
        )


class Migration(migrations.Migration):
    dependencies = [("plants", "0006_source_rule")]

    operations = [
        migrations.RunSQL(LOCK_TIMEOUT, migrations.RunSQL.noop),
        migrations.RemoveConstraint(
            model_name="plant", name="plant_portfolio_needs_zoho_link"
        ),
        # Last, so the undo checks before it changes anything.
        migrations.RunPython(
            migrations.RunPython.noop, refuse_if_unlinked_in_portfolio
        ),
        migrations.RunSQL(migrations.RunSQL.noop, LOCK_TIMEOUT),
    ]
