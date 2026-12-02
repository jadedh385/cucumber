"""Comments on a medium (U3.4b design §3.2): append-only and audited. The
database sets the version current at posting and the time.

Undo refuses while a comment exists.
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

LOCK_TIMEOUT = "SET LOCAL lock_timeout = '5s';"
COMMENTS = db_rules.U34_COMMENTS
AS_POSTED = "cucumber_media_comment_as_posted"

RULES = [
    db_rules.two_column_link(
        "media_comments_version_same_code",
        COMMENTS,
        "version_id, media_code",
        db_rules.U34_VERSIONS,
        "id, media_code",
    ),
    db_rules.audit_function(AS_POSTED, db_rules.U34_AS_POSTED_BODY),
    db_rules.append_only(COMMENTS),
    db_rules.audit(db_rules.U34_COMMENT_AUDIT),
    db_rules.truncate_noticed(COMMENTS),
    db_rules.recipe_insert_rule(COMMENTS, "as_posted", AS_POSTED),
    db_rules.Sql(
        forward=f"GRANT SELECT, INSERT ON {COMMENTS} TO cucumber_app;",
        reverse=f"REVOKE SELECT, INSERT ON {COMMENTS} FROM cucumber_app;",
    ),
]


def refuse_while_rows(
    apps: Apps, schema_editor: BaseDatabaseSchemaEditor | None
) -> None:
    """Undo: a comment is history. Locked first, so a post is waited for."""
    database = schema_editor.connection if schema_editor else connection
    with database.cursor() as cursor:
        cursor.execute(f"LOCK TABLE {COMMENTS} IN ACCESS EXCLUSIVE MODE")
        cursor.execute(f"SELECT EXISTS (SELECT 1 FROM {COMMENTS})")  # noqa: S608
        row = cursor.fetchone()
        if row and row[0]:
            raise RuntimeError(f"{COMMENTS} holds comments; it is not dropped.")


class Migration(migrations.Migration):
    dependencies = [
        ("media", "0002_in_use_from"),
        ("references", "0014_media_list_rules"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RunSQL(LOCK_TIMEOUT, migrations.RunSQL.noop),
        migrations.CreateModel(
            name="MediaComment",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                ("body", models.TextField()),
                (
                    "created_at",
                    models.DateTimeField(
                        db_default=cucumber.core.expressions.TransactionNow()
                    ),
                ),
            ],
            options={
                "db_table": "media_comments",
            },
        ),
        migrations.AddConstraint(
            model_name="mediarecipeversion",
            constraint=models.UniqueConstraint(
                fields=("id", "media_code"), name="media_recipe_versions_id_code_unique"
            ),
        ),
        migrations.AddField(
            model_name="mediacomment",
            name="created_by",
            field=models.ForeignKey(
                db_column="created_by",
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="mediacomment",
            name="media_code",
            field=models.ForeignKey(
                db_column="media_code",
                db_index=False,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="references.mediacode",
            ),
        ),
        migrations.AddField(
            model_name="mediacomment",
            name="version",
            field=models.ForeignKey(
                db_column="version_id",
                db_index=False,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="media.mediarecipeversion",
            ),
        ),
        migrations.AddIndex(
            model_name="mediacomment",
            index=models.Index(
                fields=["media_code", "-id"], name="media_comments_newest"
            ),
        ),
        migrations.AddConstraint(
            model_name="mediacomment",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("body", ""), _negated=True),
                    django.db.models.lookups.Exact(
                        models.F("body"), django.db.models.functions.text.Trim("body")
                    ),
                    models.Q(
                        ("body__regex", "^[\\t\\r\\n]|[\\t\\r\\n]$"), _negated=True
                    ),
                    django.db.models.lookups.LessThanOrEqual(
                        django.db.models.functions.text.Length("body"), 2000
                    ),
                ),
                name="media_comments_body_valid",
            ),
        ),
        *(migrations.RunSQL(rule.forward, rule.reverse) for rule in RULES),
        # Last, so the undo refuses before it drops anything.
        migrations.RunPython(migrations.RunPython.noop, refuse_while_rows),
        migrations.RunSQL(migrations.RunSQL.noop, LOCK_TIMEOUT),
    ]
