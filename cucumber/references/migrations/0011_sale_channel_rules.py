"""Sale channels are protected like the other lists (U1.4a design §3.2).

No delete, no code rename, an audit row per change, an `archive` reason to
switch one off, a `truncate` row if emptied, and an explicit
`SELECT, INSERT, UPDATE` grant to `cucumber_app`. These are triggers on the
functions `core` and `references 0007` made: no new function. The constants
are `db_rules.U14_*`, not additions to `U09_*`, which `0007` builds from.

It waits at most 5 s for a lock, both ways. Undo drops the five triggers and
takes back the UPDATE grant: the table is then as `0010` made it.
"""

from django.db import migrations

from cucumber.core import db_rules

LOCK_TIMEOUT = "SET LOCAL lock_timeout = '5s';"
TABLE = "sale_channels"
GRANT = db_rules.Sql(
    forward=f"GRANT SELECT, INSERT, UPDATE ON {TABLE} TO cucumber_app;",
    reverse=f"REVOKE UPDATE ON {TABLE} FROM cucumber_app;",
)

RULES = [
    *(db_rules.no_delete(table) for table in db_rules.U14_REFERENCE_LISTS),
    *(db_rules.code_rename(table) for table in db_rules.U14_REFERENCE_LISTS),
    *(db_rules.audit(spec) for spec in db_rules.U14_AUDITED),
    *(db_rules.reason_required(spec) for spec in db_rules.U14_SWITCH_OFFS),
    *(db_rules.truncate_noticed(table) for table in db_rules.U14_TRUNCATE_NOTICED),
    GRANT,
]


class Migration(migrations.Migration):
    dependencies = [
        ("references", "0010_sale_channels"),
        ("references", "0007_container_type_rules"),  # the shared functions
        ("core", "0007_id_sequences"),
    ]

    operations = [
        migrations.RunSQL(LOCK_TIMEOUT, migrations.RunSQL.noop),
        *(migrations.RunSQL(rule.forward, rule.reverse) for rule in RULES),
        # Last, so the undo sets it before it drops anything.
        migrations.RunSQL(migrations.RunSQL.noop, LOCK_TIMEOUT),
    ]
