"""What each database protection should look like (U0.7 design §8.1).

`guards.check()` compares the database with these. Each entry names the
migration that makes it as it is now, and is skipped until that migration
has run. A migration that changes a protection changes its entry here too,
on purpose: a function's body is pinned by its md5, so even a one-letter
change to a trigger function is reported until this file agrees.
"""

from collections.abc import Iterable
from dataclasses import dataclass

from cucumber.core import db_rules
from cucumber.core.db_rules import trigger_type

APP_ROLE = "cucumber_app"
OWNER_ROLE = "cucumber_owner"

CORE_0002 = "core.0002_protection_functions"
CORE_0003 = "core.0003_app_grants"
CORE_0005 = "core.0005_flag_grants"
U07 = "core.0006_audit_trail"
U08 = "core.0007_id_sequences"
U09 = "references.0007_container_type_rules"
U14 = "references.0011_sale_channel_rules"
U34_0014 = "references.0014_media_list_rules"  # U3.4a: the media lists
MEDIA_0001 = "media.0001_recipes"  # U3.4a: the recipe tables
MEDIA_0002 = "media.0002_in_use_from"  # U3.4b: the new in-order rule
MEDIA_0003 = "media.0003_comments"  # U3.4b: the comments
EVENTS_0002 = "events.0002_rules"
EVENTS_0005 = "events.0005_sale_once"  # U5.7
RESERVATIONS_0001 = "reservations.0001_initial"  # U5.7
PLANTS_0002 = "plants.0002_rules"
BATCHES_0002 = "batches.0002_rules"
BATCHES_0003 = "batches.0003_count_unit"
REFERENCES_0003 = "references.0003_rules"
ACCOUNTS_0001 = "accounts.0001_initial"


@dataclass(frozen=True)
class Trigger:
    table: str
    function: str
    tgtype: int  # pg_trigger.tgtype: timing and events
    arguments: tuple[str, ...] = ()


@dataclass(frozen=True)
class Function:
    md5: str  # md5 of pg_proc.prosrc, the body between the $$
    config: tuple[str, ...] = ()  # pg_proc.proconfig


@dataclass(frozen=True)
class AppRoleCheck:
    """A query that is true when the app role can get round the triggers."""

    sql: str
    problem: str
    migration: str


# ------------------------------------------------------------------ triggers

APPEND_ONLY_TYPE = trigger_type("BEFORE", "UPDATE OR DELETE")
NO_DELETE_TYPE = trigger_type("BEFORE", "DELETE")
BEFORE_UPDATE = trigger_type("BEFORE", "UPDATE")
BEFORE_INSERT = trigger_type("BEFORE", "INSERT")
BEFORE_INSERT_OR_UPDATE = trigger_type("BEFORE", "INSERT OR UPDATE")
TRUNCATE_TYPE = trigger_type("AFTER", "TRUNCATE", per="STATEMENT")

APPEND_ONLY_BY = {
    "audit_log": CORE_0002,
    "events": EVENTS_0002,
    "operations": EVENTS_0002,
    "event_reviews": EVENTS_0002,
    "skus": PLANTS_0002,
    "plant_status_changes": PLANTS_0002,
    **dict.fromkeys(db_rules.U34_RECIPE_TABLES, MEDIA_0001),  # U3.4a
    db_rules.U34_COMMENTS: MEDIA_0003,  # U3.4b
    **dict.fromkeys(db_rules.U57_TABLES, RESERVATIONS_0001),
}
NO_DELETE_BY = {
    "plants": PLANTS_0002,
    "batches": BATCHES_0002,
    **dict.fromkeys([*db_rules.REFERENCE_LISTS, "vendors"], REFERENCES_0003),
    "auth_user": U07,
    **dict.fromkeys(db_rules.U09_REFERENCE_LISTS, U09),
    **dict.fromkeys(db_rules.U14_REFERENCE_LISTS, U14),
    **dict.fromkeys(db_rules.U34_REFERENCE_LISTS, U34_0014),
}
CODE_RENAME_BY = {
    **dict.fromkeys(db_rules.REFERENCE_LISTS, REFERENCES_0003),
    **dict.fromkeys(db_rules.U09_REFERENCE_LISTS, U09),
    **dict.fromkeys(db_rules.U14_REFERENCE_LISTS, U14),
    **dict.fromkeys(db_rules.U34_REFERENCE_LISTS, U34_0014),
}


def audit_triggers(
    specs: Iterable[db_rules.Audited], migration: str
) -> dict[str, tuple[Trigger, str]]:
    """U0.7 §4.1: the trail, one trigger per audited table."""
    return {
        f"{spec.table}_audit": (
            Trigger(
                spec.table,
                "cucumber_audit",
                trigger_type("AFTER", spec.events),
                spec.arguments,
            ),
            migration,
        )
        for spec in specs
    }


def reason_triggers(
    specs: Iterable[db_rules.SwitchOff], migration: str
) -> dict[str, tuple[Trigger, str]]:
    """U0.7 §4.2: no switching off without a reason."""
    return {
        f"{spec.table}_reason_required": (
            Trigger(
                spec.table,
                "cucumber_reason_required",
                BEFORE_INSERT_OR_UPDATE,
                spec.arguments,
            ),
            migration,
        )
        for spec in specs
    }


def truncate_triggers(
    tables: Iterable[str], migration: str
) -> dict[str, tuple[Trigger, str]]:
    """U0.7 §4.4: an emptied table leaves a `truncate` row."""
    return {
        f"{table}_truncate_noticed": (
            Trigger(table, "cucumber_truncate_noticed", TRUNCATE_TYPE),
            migration,
        )
        for table in tables
    }


TRIGGERS: dict[str, tuple[Trigger, str]] = {
    **{
        f"{table}_append_only": (
            Trigger(table, "cucumber_append_only", APPEND_ONLY_TYPE),
            migration,
        )
        for table, migration in APPEND_ONLY_BY.items()
    },
    **{
        f"{table}_no_delete": (
            Trigger(table, "cucumber_no_delete", NO_DELETE_TYPE),
            migration,
        )
        for table, migration in NO_DELETE_BY.items()
    },
    **{
        f"{table}_code_rename": (
            Trigger(table, "cucumber_code_rename", BEFORE_UPDATE),
            migration,
        )
        for table, migration in CODE_RENAME_BY.items()
    },
    "plant_sku_static": (
        Trigger("plants", "plant_sku_static", BEFORE_UPDATE),
        PLANTS_0002,
    ),
    "events_recorded_at_now": (
        Trigger("events", "events_recorded_at_now", BEFORE_INSERT),
        EVENTS_0002,
    ),
    # U0.7: the trail (§4.1), the reason rule (§4.2), TRUNCATE (§4.4), §3.2.
    **audit_triggers(db_rules.AUDITED_TABLES, U07),
    **reason_triggers(db_rules.SWITCH_OFFS, U07),
    **truncate_triggers(db_rules.TRUNCATE_NOTICED_TABLES, U07),
    "audit_log_stamp": (Trigger("audit_log", "audit_log_stamp", BEFORE_INSERT), U07),
    "auth_user_system_username_fixed": (
        Trigger("auth_user", "cucumber_system_username_fixed", BEFORE_UPDATE),
        U07,
    ),
    # U0.8 §5.1: ids from the sequence, and never changed.
    **{
        f"{table}_id_from_sequence": (
            Trigger(
                table,
                "cucumber_id_from_sequence",
                BEFORE_INSERT,
                (db_rules.sequence_of(table),),
            ),
            U08,
        )
        for table in db_rules.ID_TABLES
    },
    **{
        f"{table}_id_fixed": (Trigger(table, "cucumber_id_fixed", BEFORE_UPDATE), U08)
        for table in db_rules.ID_FIXED_TABLES
    },
    # U0.9 §2.3: container_types like the other lists (its no-delete and
    # code-rename triggers are above), and the two owner-only rules.
    **audit_triggers(db_rules.U09_AUDITED, U09),
    **reason_triggers(db_rules.U09_SWITCH_OFFS, U09),
    **truncate_triggers(db_rules.U09_TRUNCATE_NOTICED, U09),
    # U1.4a §3.2: sale_channels like the other lists.
    **audit_triggers(db_rules.U14_AUDITED, U14),
    **reason_triggers(db_rules.U14_SWITCH_OFFS, U14),
    **truncate_triggers(db_rules.U14_TRUNCATE_NOTICED, U14),
    # U3.4a §3.1–3.2: the media lists like the other lists, and the recipe tables.
    **audit_triggers(db_rules.U34_AUDITED, U34_0014),
    **reason_triggers(db_rules.U34_SWITCH_OFFS, U34_0014),
    **truncate_triggers(db_rules.U34_TRUNCATE_NOTICED, U34_0014),
    **audit_triggers([db_rules.U34_VERSION_AUDIT], MEDIA_0001),
    **truncate_triggers(db_rules.U34_RECIPE_TABLES, MEDIA_0001),
    "media_recipe_versions_in_order": (
        Trigger(
            db_rules.U34_VERSIONS, "cucumber_recipe_version_in_order", BEFORE_INSERT
        ),
        MEDIA_0001,
    ),
    "media_recipe_lines_with_version": (
        Trigger(db_rules.U34_LINES, "cucumber_recipe_line_with_version", BEFORE_INSERT),
        MEDIA_0001,
    ),
    # U3.4b §3.2: comments (append-only above).
    **audit_triggers([db_rules.U34_COMMENT_AUDIT], MEDIA_0003),
    **truncate_triggers([db_rules.U34_COMMENTS], MEDIA_0003),
    # U5.7 §3: reservations (append-only above), and one sale per order.
    **audit_triggers(db_rules.U57_AUDITED, RESERVATIONS_0001),
    **truncate_triggers(db_rules.U57_TABLES, RESERVATIONS_0001),
    **{
        f"{table}_id_from_sequence": (
            Trigger(
                table,
                "cucumber_id_from_sequence",
                BEFORE_INSERT,
                (db_rules.EVENT_IDS,),
            ),
            RESERVATIONS_0001,
        )
        for table in db_rules.U57_TABLES
    },
    "events_sale_once": (
        Trigger("events", "cucumber_sale_once", BEFORE_INSERT),
        EVENTS_0005,
    ),
    "media_comments_as_posted": (
        Trigger(
            db_rules.U34_COMMENTS, "cucumber_media_comment_as_posted", BEFORE_INSERT
        ),
        MEDIA_0003,
    ),
    **{
        spec.rule: (
            Trigger(
                spec.table,
                "cucumber_owner_only",
                BEFORE_INSERT_OR_UPDATE,
                spec.arguments,
            ),
            U09,
        )
        for spec in db_rules.OWNER_ONLY
    },
    # U1.3 §7: a batch's count unit never changes; a seed lot stays at S0.
    **{
        name: (Trigger("batches", name, BEFORE_UPDATE), BATCHES_0003)
        for name in db_rules.BATCH_UNIT_FUNCTIONS
    },
}

# ----------------------------------------------------------------- functions

FIXED_SEARCH_PATH = (f"search_path={db_rules.SEARCH_PATH}",)

FUNCTIONS: dict[str, tuple[Function, str]] = {
    "cucumber_append_only": (Function("7bdd6eea648eff40c4afea7ae00aa29b"), CORE_0002),
    "cucumber_no_delete": (Function("4eddf5ec2f0156dd3bcffbd3fedef00a"), CORE_0002),
    "cucumber_code_rename": (Function("d0407593fe12ebc99cbbf0aef032ca30"), CORE_0002),
    "plant_sku_static": (Function("f51c40c6ffb137669eccb8fbaa842e3c"), PLANTS_0002),
    "events_recorded_at_now": (
        Function("6b39bcb8499eae732cc2b6620ea91a7f"),
        EVENTS_0002,
    ),
    "cucumber_audit": (
        Function("c3b863e03ddaf1ce53e760c46ff4cd84", FIXED_SEARCH_PATH),
        U07,
    ),
    "cucumber_reason_required": (
        Function("85214ff55acc9bd801da429095eab6ab", FIXED_SEARCH_PATH),
        U07,
    ),
    "cucumber_truncate_noticed": (
        Function("047c6677192ed22753e934b09ed1d058", FIXED_SEARCH_PATH),
        U07,
    ),
    "audit_log_stamp": (
        Function("b265eb44fc5ee489b61a4d3b653ca266", FIXED_SEARCH_PATH),
        U07,
    ),
    "cucumber_system_username_fixed": (
        Function("5510fc28a2d34167763007fdd8d561a1", FIXED_SEARCH_PATH),
        U07,
    ),
    "cucumber_id_from_sequence": (
        Function("ae9507ce29a8e96229b3224cd1f81363", FIXED_SEARCH_PATH),
        U08,
    ),
    "cucumber_id_fixed": (
        Function("269f3b59cc606dcd1e136feb7b821d88", FIXED_SEARCH_PATH),
        U08,
    ),
    "cucumber_owner_only": (
        Function("11bdda9bec339790dfef4993f3ce1a3d", FIXED_SEARCH_PATH),
        U09,
    ),
    "batch_count_unit_fixed": (
        Function("09a906c661e63bdf3fd64c55f0f5bd0d", FIXED_SEARCH_PATH),
        BATCHES_0003,
    ),
    "batch_seed_stage_fixed": (
        Function("51b70124f5392b176207eded77e15704", FIXED_SEARCH_PATH),
        BATCHES_0003,
    ),
    "cucumber_recipe_version_in_order": (
        Function("3a71a0005f2a71c0515e47a0d0b5d2e5", FIXED_SEARCH_PATH),
        MEDIA_0002,
    ),
    "cucumber_recipe_line_with_version": (
        Function("bf49d46e5880af70aa108d199155441c", FIXED_SEARCH_PATH),
        MEDIA_0001,
    ),
    "cucumber_media_comment_as_posted": (
        Function("9dd70df607e334667913a1549e25ec3b", FIXED_SEARCH_PATH),
        MEDIA_0003,
    ),
    "cucumber_sale_once": (
        Function("f538d05b0fcb590b626050c4acb89be8", FIXED_SEARCH_PATH),
        EVENTS_0005,
    ),
}

# ----------------------------------------------------------------- sequences
#
# U0.8 §5.1: the generator that hands out each table's `id` (no default on
# the column; the `<table>_id_from_sequence` trigger calls `nextval`).

SEQUENCES = {table: db_rules.sequence_of(table) for table in db_rules.ID_TABLES}

# -------------------------------------------------------------------- grants
#
# Exactly what `cucumber_app` may do with each table: core 0003, core 0005,
# accounts 0001's DELETE grants and U0.7's revoke. A table missing here is
# reported, so a new table can't take the default grants unnoticed.

TABLE_PRIVILEGES = (
    "SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER",
)  # fmt: skip
COLUMN_PRIVILEGES = ("SELECT", "INSERT", "UPDATE", "REFERENCES")

READ = frozenset({"SELECT"})
ADD = frozenset({"SELECT", "INSERT"})
ADD_CHANGE = frozenset({"SELECT", "INSERT", "UPDATE"})
ADD_REMOVE = frozenset({"SELECT", "INSERT", "DELETE"})
ALL_BUT_TRUNCATE = frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"})

PRIVILEGES: dict[str, tuple[frozenset[str], str]] = {
    **dict.fromkeys(APPEND_ONLY_BY, (ADD, CORE_0003)),
    **dict.fromkeys(
        ["plants", "batches", *db_rules.REFERENCE_LISTS, "vendors", "auth_user"],
        (ADD_CHANGE, CORE_0003),
    ),
    **dict.fromkeys(
        ["django_session", "auth_user_groups"], (ALL_BUT_TRUNCATE, CORE_0003)
    ),
    **dict.fromkeys(
        [
            "auth_group",
            "auth_permission",
            "auth_group_permissions",
            "django_content_type",
            "django_migrations",
        ],
        (READ, CORE_0003),
    ),
    "auth_user_user_permissions": (READ, U07),
    **dict.fromkeys(
        ["accounts_login_failure", "accounts_password_change_due"],
        (ADD_REMOVE, ACCOUNTS_0001),
    ),
    "waffle_flag": (frozenset({"SELECT", "UPDATE"}), CORE_0005),
    "waffle_flag_groups": (ADD_REMOVE, CORE_0005),
    **dict.fromkeys(
        ["waffle_flag_users", "waffle_switch", "waffle_sample"], (READ, CORE_0005)
    ),
    # U0.9 §2.3: an explicit grant, not the default privileges (U0.8 L2).
    **dict.fromkeys(db_rules.U09_REFERENCE_LISTS, (ADD_CHANGE, U09)),
    **dict.fromkeys(db_rules.U14_REFERENCE_LISTS, (ADD_CHANGE, U14)),
    # U3.4a: the lists may be changed by the app; the recipe tables only added to.
    **dict.fromkeys(db_rules.U34_REFERENCE_LISTS, (ADD_CHANGE, U34_0014)),
    **dict.fromkeys(db_rules.U34_RECIPE_TABLES, (ADD, MEDIA_0001)),
    db_rules.U34_COMMENTS: (ADD, MEDIA_0003),
    **dict.fromkeys(db_rules.U57_TABLES, (ADD, RESERVATIONS_0001)),
}

# ------------------------------------------------------------------ app role
#
# Any of these would let the app role switch the triggers off or catch the
# audit rows (review M1). The queries take %(app)s and %(owner)s.

APP_ROLE_CHECKS = {
    "superuser": AppRoleCheck(
        "SELECT coalesce("
        "(SELECT rolsuper FROM pg_roles WHERE rolname = %(app)s), false)",
        f"{APP_ROLE} is a superuser",
        CORE_0003,
    ),
    "owner member": AppRoleCheck(
        "SELECT pg_has_role(%(app)s, %(owner)s, 'MEMBER')",
        f"{APP_ROLE} is a member of {OWNER_ROLE}",
        CORE_0003,
    ),
    "create roles": AppRoleCheck(
        "SELECT coalesce("
        "(SELECT rolcreaterole FROM pg_roles WHERE rolname = %(app)s), false)",
        f"{APP_ROLE} may create roles",
        CORE_0003,
    ),
    "bypass row security": AppRoleCheck(
        "SELECT coalesce("
        "(SELECT rolbypassrls FROM pg_roles WHERE rolname = %(app)s), false)",
        f"{APP_ROLE} bypasses row security",
        CORE_0003,
    ),
    "replication": AppRoleCheck(
        "SELECT coalesce("
        "(SELECT rolreplication FROM pg_roles WHERE rolname = %(app)s), false)",
        f"{APP_ROLE} may start replication",
        CORE_0003,
    ),
    "role setting": AppRoleCheck(
        "SELECT EXISTS (SELECT 1 FROM pg_db_role_setting s"
        " JOIN pg_roles r ON r.oid = s.setrole WHERE r.rolname = %(app)s"
        " AND array_to_string(s.setconfig, ',') LIKE '%%session_replication_role%%')",
        f"{APP_ROLE} has session_replication_role set, which switches triggers off",
        CORE_0003,
    ),
    "temp": AppRoleCheck(
        "SELECT has_database_privilege(%(app)s, current_database(), 'TEMP')",
        f"{APP_ROLE} may make TEMP tables in this database",
        U07,
    ),
    "create": AppRoleCheck(
        "SELECT has_schema_privilege(%(app)s, 'public', 'CREATE')",
        f"{APP_ROLE} may CREATE tables in schema public",
        CORE_0003,
    ),
    # U0.8 §6: `nextval` needs only USAGE; UPDATE would allow `setval`.
    "sequence update": AppRoleCheck(
        "SELECT EXISTS (SELECT 1"  # noqa: S608 (the SEQUENCES names, fixed)
        f" FROM unnest(ARRAY[{db_rules.quoted(tuple(SEQUENCES.values()))}]) AS s(name)"
        " JOIN pg_class c ON c.oid = to_regclass(s.name)"
        " WHERE has_sequence_privilege(%(app)s, c.oid, 'UPDATE'))",
        f"{APP_ROLE} may UPDATE a number generator, so it could move one (setval)",
        U08,
    ),
}
