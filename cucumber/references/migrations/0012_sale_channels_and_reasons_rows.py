"""The four sale channels and the Contamination and Out reasons (U1.4a design §3.2).

- `shopify` (Shopify), `line` (LINE), `walk_in` (Walk-in), `other` (Other):
  the Admin edits the list afterwards (Q5 b).
- Contamination: Fungal, Bacterial, Pest, Unknown, Other. Out: Given away, Used
  for a trial, Discarded, Other (Q1 a). Codes follow `references 0002`'s rule.

Written as System (`via = 'migration'`), so each has its audit row, after
checking System exists (as `0008` does). A row already there is kept.

Undo refuses while an event or an audit row uses a seeded reason, or while
`sale_channels` holds a channel nobody seeded. Otherwise it removes only the
seeded rows, with a `delete` audit row each (the audit trigger doesn't fire on
DELETE), through `0008`'s helpers.
"""

import importlib

from django.apps.registry import Apps
from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.backends.utils import CursorWrapper

# 0008 holds the one copy of the System, audit-row and trigger-off helpers.
labels = importlib.import_module("cucumber.references.migrations.0008_labels_and_seed")

CHANNELS = {
    "shopify": "Shopify",
    "line": "LINE",
    "walk_in": "Walk-in",
    "other": "Other",
}
REASONS = {
    "contamination": ["Fungal", "Bacterial", "Pest", "Unknown", "Other"],
    "out": ["Given away", "Used for a trial", "Discarded", "Other"],
}
REFUSED = (
    "Refusing to undo the U1.4a channels and reasons: {blockers}. Restore the"
    " copy from before the release instead."
)


def reason_code(applies_to: str, label: str) -> str:
    """references 0002's `reason_code`; a migration doesn't import app code."""
    return f"{applies_to}_{label.lower().replace(' ', '_')}"


def seeded_reasons() -> dict[str, tuple[str, str]]:
    """code: (label, list) for every reason this migration adds."""
    return {
        reason_code(applies_to, label): (label, applies_to)
        for applies_to, names in REASONS.items()
        for label in names
    }


def seed(apps: Apps, schema_editor: BaseDatabaseSchemaEditor | None) -> None:
    with labels.cursor_for(schema_editor) as cursor:
        labels.as_system(cursor)
        for code, label in CHANNELS.items():
            cursor.execute(
                "INSERT INTO sale_channels (code, label) VALUES (%s, %s)"
                " ON CONFLICT (code) DO NOTHING",
                [code, label],
            )
        for code, (label, applies_to) in seeded_reasons().items():
            cursor.execute(
                "INSERT INTO reasons (code, label, applies_to) VALUES (%s, %s, %s)"
                " ON CONFLICT (code) DO NOTHING",
                [code, label, applies_to],
            )


# ------------------------------------------------------------------- undo
def reasons_in_use(cursor: CursorWrapper) -> list[str]:
    codes = list(seeded_reasons())
    cursor.execute(
        "SELECT reason_code FROM events WHERE reason_code = ANY(%s)"
        " UNION SELECT reason_code FROM audit_log WHERE reason_code = ANY(%s)"
        " ORDER BY 1",
        [codes, codes],
    )
    return [f"{code} (a reason in use)" for (code,) in cursor.fetchall()]


def channels_added(cursor: CursorWrapper) -> list[str]:
    cursor.execute(
        "SELECT code FROM sale_channels WHERE code <> ALL(%s) ORDER BY code",
        [list(CHANNELS)],
    )
    return [f"{code} (a channel added since)" for (code,) in cursor.fetchall()]


def present(cursor: CursorWrapper, table: str, codes: list[str]) -> list[str]:
    cursor.execute(
        f"SELECT code FROM {table} WHERE code = ANY(%s)",  # noqa: S608 (constants)
        [codes],
    )
    return [str(code) for (code,) in cursor.fetchall()]


def unseed(apps: Apps, schema_editor: BaseDatabaseSchemaEditor | None) -> None:
    with labels.cursor_for(schema_editor) as cursor:
        blockers = [*reasons_in_use(cursor), *channels_added(cursor)]
        if blockers:
            raise RuntimeError(REFUSED.format(blockers=", ".join(blockers)))
        rows = {
            "sale_channels": present(cursor, "sale_channels", list(CHANNELS)),
            "reasons": present(cursor, "reasons", list(seeded_reasons())),
        }
        if not any(rows.values()):
            return  # nothing seeded here (a flushed database): no actor needed
        labels.as_system(cursor)
        for table, codes in rows.items():
            if codes:
                labels.remove_seeded(cursor, table, codes)


class Migration(migrations.Migration):
    dependencies = [
        ("references", "0011_sale_channel_rules"),
        ("accounts", "0007_system_account"),  # System, who makes the changes
    ]

    operations = [migrations.RunPython(seed, unseed)]
