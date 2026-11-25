"""The media lists are protected like the other lists (U3.4a design §3.2).

No delete, no code rename, an audit row per change, an `archive` reason to
switch one off, a `truncate` row if emptied, and an explicit
`SELECT, INSERT, UPDATE` grant to `cucumber_app` (the default grant is
`SELECT, INSERT` only). The triggers are the shared functions of `core` and
`references 0007`. The constants are `db_rules.U34_*`.

It waits at most 5 s for a lock, both ways. Undo drops the triggers and takes
back the UPDATE grant: the tables are then as `0013` made them.
"""

from django.db import migrations

from cucumber.core import db_rules

LOCK_TIMEOUT = "SET LOCAL lock_timeout = '5s';"
GRANTS = [
    db_rules.Sql(
        forward=f"GRANT SELECT, INSERT, UPDATE ON {table} TO cucumber_app;",
        reverse=f"REVOKE UPDATE ON {table} FROM cucumber_app;",
    )
    for table in db_rules.U34_REFERENCE_LISTS
]

RULES = [
    *(db_rules.no_delete(table) for table in db_rules.U34_REFERENCE_LISTS),
    *(db_rules.code_rename(table) for table in db_rules.U34_REFERENCE_LISTS),
    *(db_rules.audit(spec) for spec in db_rules.U34_AUDITED),
    *(db_rules.reason_required(spec) for spec in db_rules.U34_SWITCH_OFFS),
    *(db_rules.truncate_noticed(table) for table in db_rules.U34_TRUNCATE_NOTICED),
    *GRANTS,
]


class Migration(migrations.Migration):
    dependencies = [
        ("references", "0013_media_lists"),
        ("references", "0007_container_type_rules"),  # the shared functions
        ("core", "0007_id_sequences"),
    ]

    operations = [
        migrations.RunSQL(LOCK_TIMEOUT, migrations.RunSQL.noop),
        *(migrations.RunSQL(rule.forward, rule.reverse) for rule in RULES),
        # Last, so the undo sets the timeout before it drops anything.
        migrations.RunSQL(migrations.RunSQL.noop, LOCK_TIMEOUT),
    ]
