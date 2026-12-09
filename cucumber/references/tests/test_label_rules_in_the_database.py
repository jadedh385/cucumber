"""U0.10b AC33, design §6, §7, §12: the label rules the database keeps itself.

`<table>_label_chars` (NFC, no Cc/Cf/Zl/Zp) on all five lists and a unique
index on `lower(label)` (genera: `lower(name)`, still `genera_name_unique`),
refused by name for the app user; each range boundary of the class refused.
Migration `0009`: its pre-check names every row the new rules would refuse,
and its undo puts back the exact-case `genera_name_unique`.

Contract the G3 build follows: `0009` has
`refuse_labels_that_dont_fit(apps, schema_editor=None)`, raising a
`RuntimeError` naming table and code. Before G3 these fail on "Cannot find
a migration" or on the missing constraints.
"""

import pytest
from django.apps import apps

from cucumber.core.tests.rows import (
    AppConnection,
    fetch_all,
    insert,
    refused_by,
    run,
    update,
)
from cucumber.core.tests.stock import restore_reference_rows
from cucumber.core.tests.trail import as_system, system_id
from cucumber.references.lists import ListName
from cucumber.references.tests.support import SEEDED, label_column, seed_media_lists
from cucumber.references.tests.test_label_rules import is_hidden
from cucumber.references.tests.test_list_rules_in_the_database import as_app
from cucumber.references.tests.test_reference_migrations import (
    REFERENCES_0008,
    committing,
    forward_again,  # noqa: F401 (a fixture)
    migrate,
    migration,
)

pytestmark = pytest.mark.django_db

REFERENCES_0009 = "0009_label_rules"
TABLES = [name.value for name in SEEDED]
UNIQUE_INDEX = {table: f"{table}_label_unique" for table in TABLES} | {
    "genera": "genera_name_unique"
}

# A row of each list that `restore_reference_rows` puts back.
RESTORED = {
    "stages": "P2",
    "media_codes": "M001",
    "locations": "lab",
    "genera": "PHL",
    "container_types": "magenta_box",
    "sale_channels": "shopify",
    "media_components": "cmp_seed",
    "media_units": "unit_seed",
}


def relabel(table: str, label: str) -> None:
    """As the owner, in the test's transaction: the database's rules only."""
    name = ListName(table)
    with as_system():
        update(table, SEEDED[name], {label_column(name): label}, "code")


def hidden_ranges() -> list[tuple[int, int]]:
    ranges: list[tuple[int, int]] = []
    for point in range(1, 0x110000):
        if 0xD800 <= point <= 0xDFFF:
            continue
        if not is_hidden(point):
            continue
        if ranges and ranges[-1][1] == point - 1:
            ranges[-1] = (ranges[-1][0], point)
        else:
            ranges.append((point, point))
    return ranges


BOUNDARIES = sorted({point for pair in hidden_ranges() for point in pair})


# ------------------------------------------------------- the constraints
def test_the_new_rules_are_in_the_catalogue() -> None:
    checks = {row[0] for row in fetch_all("SELECT conname FROM pg_constraint")}
    indexes = {
        str(name): str(sql)
        for name, sql in fetch_all("SELECT indexname, indexdef FROM pg_indexes")
    }

    assert [t for t in TABLES if f"{t}_label_chars" not in checks] == []
    for index in UNIQUE_INDEX.values():
        assert "lower(" in str(indexes.get(index, "")).lower(), index


@pytest.mark.parametrize("table", TABLES)
def test_a_hidden_character_is_refused_by_its_tables_rule(table: str) -> None:
    with refused_by(f"{table}_label_chars"):
        relabel(table, "Agar\u200bmix")


@pytest.mark.parametrize("table", TABLES)
def test_a_label_not_in_nfc_is_refused(table: str) -> None:
    with refused_by(f"{table}_label_chars"):
        relabel(table, "Café")


@pytest.mark.parametrize("point", BOUNDARIES, ids=hex)
def test_each_range_boundary_is_refused(point: int) -> None:
    with refused_by("media_codes_label_chars"):
        relabel("media_codes", f"x{chr(point)}x")


@pytest.mark.parametrize("label", ["Agar mix", "Agar\xa0mix", "Caf\xe9", "x¡x"])
def test_a_label_just_outside_the_class_is_kept(label: str) -> None:
    relabel("media_codes", label)


@pytest.mark.parametrize("table", ["media_codes", "container_types", "genera"])
def test_a_case_only_clash_is_refused_by_the_unique_index(table: str) -> None:
    column = label_column(ListName(table))
    code = {"media_codes": "M777", "container_types": "jiffy_pot", "genera": "XYZ"}
    relabel(table, "Glass jar")

    with refused_by(UNIQUE_INDEX[table]), as_system():
        insert(
            table, {"code": code[table], column: "GLASS JAR", "active": True}, "code"
        )


@pytest.mark.django_db(transaction=True)
def test_the_app_user_is_refused_by_name_on_every_list(app_db: AppConnection) -> None:
    restore_reference_rows()  # an earlier committing test's flush emptied the lists
    seed_media_lists()  # U3.4a: no migration loads them
    ended = {
        table: as_app(
            app_db,
            f"UPDATE {table} SET {label_column(ListName(table))} = 'A\u200bB'"  # noqa: S608
            f" WHERE code = '{RESTORED[table]}'",
            named=system_id(),
            reason=None,
        )
        for table in TABLES
    }

    assert ended == {table: f"{table}_label_chars" for table in TABLES}


def test_the_collation_is_recorded() -> None:
    """Design §6 limit: G2 records `datcollate` (the build notes)."""
    ((collation,),) = fetch_all(
        "SELECT datcollate FROM pg_database WHERE datname = current_database()"
    )
    assert collation


# ------------------------------------------------- 0009's pre-check (§7.1)
def test_0009_names_every_row_the_new_rules_would_refuse() -> None:
    step = migration(REFERENCES_0009)
    for table in TABLES:
        run(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {table}_label_chars")
        run(f"DROP INDEX IF EXISTS {UNIQUE_INDEX[table]}")
    run("ALTER TABLE genera DROP CONSTRAINT IF EXISTS genera_name_unique")
    relabel("media_codes", "Café")  # not NFC
    relabel("container_types", "Jar\u200b")  # hidden character
    with as_system():
        insert("genera", {"code": "XYZ", "name": "hyacinth", "active": True}, "code")
        update("genera", "HYA", {"name": "Hyacinth"}, "code")

    with pytest.raises(RuntimeError) as caught:
        step.refuse_labels_that_dont_fit(apps, None)

    message = str(caught.value)
    for named in [
        "media_codes",
        "M001",
        "container_types",
        "magenta_box",
        "genera",
        "XYZ",
    ]:
        assert named in message


def test_0009_passes_when_every_row_fits() -> None:
    migration(REFERENCES_0009).refuse_labels_that_dont_fit(apps, None)


@committing
@pytest.mark.usefixtures("forward_again")
def test_0009_undo_restores_the_exact_case_genus_rule_and_forward_again() -> None:
    migrate(REFERENCES_0009)
    migrate(REFERENCES_0008)
    checks = {row[0] for row in fetch_all("SELECT conname FROM pg_constraint")}
    indexes = {
        str(name): str(sql)
        for name, sql in fetch_all("SELECT indexname, indexdef FROM pg_indexes")
    }

    assert [t for t in TABLES if f"{t}_label_chars" in checks] == []
    assert [t for t in TABLES if f"{t}_label_unique" in indexes] == []
    assert "genera_name_unique" in checks
    assert "lower(" not in str(indexes.get("genera_name_unique", "")).lower()

    migrate(REFERENCES_0009)
    assert "media_codes_label_chars" in {
        row[0] for row in fetch_all("SELECT conname FROM pg_constraint")
    }
