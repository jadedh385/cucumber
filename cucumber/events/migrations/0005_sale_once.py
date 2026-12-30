"""One sale per order from a batch, unless it was voided (U5.7 design F2).

An index and a BEFORE INSERT trigger: no stored row is read or changed, so past
duplicates don't stop it. Undo drops both; nothing is lost.
"""

from django.db import migrations, models
from django.db.models.functions import Lower

from cucumber.core import db_rules

LOCK_TIMEOUT = "SET LOCAL lock_timeout = '5s';"
FUNCTION = db_rules.audit_function("cucumber_sale_once", db_rules.SALE_ONCE_BODY)


class Migration(migrations.Migration):
    dependencies = [("events", "0004_subculture_no_units")]

    operations = [
        migrations.RunSQL(LOCK_TIMEOUT, migrations.RunSQL.noop),
        migrations.AddIndex(
            model_name="event",
            index=models.Index(
                models.F("batch"),
                models.F("sale_channel"),
                Lower("order_id"),
                name="events_sale_order",
                condition=models.Q(("action", "sale")),
            ),
        ),
        migrations.RunSQL(FUNCTION.forward, FUNCTION.reverse),
        migrations.RunSQL(
            "CREATE TRIGGER events_sale_once BEFORE INSERT ON events FOR EACH ROW"
            " EXECUTE FUNCTION cucumber_sale_once();",
            "DROP TRIGGER events_sale_once ON events;",
        ),
        migrations.RunSQL(migrations.RunSQL.noop, LOCK_TIMEOUT),
    ]
