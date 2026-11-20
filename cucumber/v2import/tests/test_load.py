"""U1.10a AC3–AC14, AC16 (design §4.3): the one transaction.

These tests commit, and the database is emptied after each, so each puts
back the reference rows it needs (`ready_database`). `plants_add` stays off,
as on production until U1.10b (AC17).
"""

import uuid
from collections.abc import Sequence
from dataclasses import replace
from datetime import date, time
from pathlib import Path

import pytest
from django.contrib.auth.models import User

from cucumber.core.dates import bangkok_today
from cucumber.core.refusals import Refused, refuse
from cucumber.core.tests.rows import as_int, fetch_all, fetch_one
from cucumber.core.tests.stock import live_count
from cucumber.core.tests.trail import audit_mark, audit_rows_since
from cucumber.events.models import Event
from cucumber.events.services import NewEvent, Saved
from cucumber.ids.issuing import next_sku
from cucumber.plants.models import Plant, Sku
from cucumber.v2import import load as load_module
from cucumber.v2import.load import ImportRefused, Result, run_import
from cucumber.v2import.tests.support import (
    INVENTORY,
    LOADED_BATCHES,
    V2_TOTALS,
    append_row,
    count_of,
    export_copy,
    import_admin,
    ready_database,
    set_cell,
)

pytestmark = pytest.mark.django_db(transaction=True)

TABLES = (
    "plants", "batches", "events", "operations", "skus", "genera",
    "plant_status_changes", "event_reviews",
)  # fmt: skip


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    ready_database()
    return export_copy(tmp_path)


@pytest.fixture
def admin(folder: Path) -> User:
    return import_admin()


def commit(folder: Path, admin: User) -> Result:
    return run_import(folder, admin, bangkok_today(), commit=True)


def dry(folder: Path, admin: User) -> Result:
    return run_import(folder, admin, bangkok_today(), commit=False)


def counts() -> dict[str, int]:
    return {table: count_of(table) for table in TABLES}


def sequences() -> list[tuple[object, ...]]:
    return fetch_all("SELECT sequencename, last_value FROM pg_sequences ORDER BY 1")


def batch_of_key(key: str) -> int:
    """The batch whose Intake note starts with the repeat key."""
    return as_int(
        fetch_one(
            "SELECT batch_id FROM events WHERE action = 'intake' AND note LIKE %s",
            [f"V2 {key} %"],
        )[0]
    )


# ------------------------------------------------------------------ AC11


def test_ac11_a_dry_run_writes_nothing_and_takes_no_id(
    folder: Path, admin: User
) -> None:
    before_counts, before_sequences = counts(), sequences()

    result = dry(folder, admin)

    assert counts() == before_counts
    assert sequences() == before_sequences  # not even an id was taken
    assert result.committed is False
    assert result.plan.rejected == {}


def test_ac11_a_dry_run_plans_every_batch_and_matches_its_own_totals(
    folder: Path, admin: User
) -> None:
    result = dry(folder, admin)

    assert len(result.plan.batches) == LOADED_BATCHES
    assert result.matches
    assert {t.label: t.v2_total for t in result.totals if t.v2_total} == {
        sku: total for sku, total in V2_TOTALS.items() if total
    }


def test_ac11_the_database_is_writable_again_after_a_dry_run(
    folder: Path, admin: User
) -> None:
    dry(folder, admin)

    commit(folder, admin)  # a read-only flag must not outlive the dry run

    assert count_of("batches") == LOADED_BATCHES


def test_ac11_a_dry_run_is_refused_by_the_database_if_it_ever_writes(
    folder: Path, admin: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The guard is PostgreSQL's, not the code's: a write inside raises."""
    from django.db import connection
    from django.db.utils import InternalError

    real = load_module.make_plan

    def sneaky(*args: object, **kwargs: object) -> object:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE genera SET active = active")
        return real(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(load_module, "make_plan", sneaky)

    with pytest.raises(
        InternalError
    ):  # "cannot execute UPDATE in a read-only transaction"
        dry(folder, admin)


# --------------------------------------------------------------- AC3–AC6


def test_ac3_the_importer_adds_the_missing_genera_as_the_admin(
    folder: Path, admin: User
) -> None:
    mark = audit_mark()

    commit(folder, admin)

    added = {str(r[0]): str(r[1]) for r in fetch_all("SELECT code, name FROM genera")}
    assert added["MON"] == "Monstera Deliciosa"
    assert added["WWS"] == "Welwitschia"
    rows = [r for r in audit_rows_since(mark, "genera") if r.action == "insert"]
    assert len(rows) == 4
    assert {r.actor_id for r in rows} == {admin.pk}
    assert {r.via for r in rows} == {"v2_import"}


def test_ac3_every_planned_plant_is_created_with_its_status_and_source(
    folder: Path, admin: User
) -> None:
    commit(folder, admin)

    by_name = {p.full_name: p for p in Plant.objects.all()}
    assert len(by_name) == 16
    assert by_name["Obliqua"].status == "portfolio"
    assert by_name["Carnosa"].status == "collection"
    assert by_name["Carnosa"].source == "unknown"
    assert by_name["Melanochrysum"].source == "propagated"
    assert Plant.objects.filter(status="portfolio").count() == 11


def test_ac6_a_stocked_plant_keeps_its_v2_sku_and_the_counter_ends_past_it(
    folder: Path, admin: User
) -> None:
    commit(folder, admin)

    kept = set(Sku.objects.values_list("sku", flat=True))
    assert kept == {
        "PHL001", "PHL002", "PHL003", "ALC002", "MON001", "MON002",
        "PGC001", "PGC002", "PGC003", "ANT001", "WWS001",
    }  # fmt: skip
    assert next_sku("PHL") == "PHL004"
    assert next_sku("PGC") == "PGC004"
    assert next_sku("ALC") == "ALC003"  # ALC001 is a Collection plant: no SKU


def test_ac6_a_collection_plant_has_no_sku_and_hoya_numbering_starts_again(
    folder: Path, admin: User
) -> None:
    commit(folder, admin)

    assert not Plant.objects.filter(status="collection", sku__isnull=False).exists()
    assert next_sku("HYA") == "HYA001"  # Owner, Q5: a new HYA001 is a new plant


def test_ac6_each_promotion_is_in_the_status_history_with_its_v2_sku(
    folder: Path, admin: User
) -> None:
    commit(folder, admin)

    rows = fetch_all(
        "SELECT sku_assigned FROM plant_status_changes WHERE to_status = 'portfolio'"
    )
    assert {str(r[0]) for r in rows} == set(Sku.objects.values_list("sku", flat=True))


def test_ac17_the_plants_add_flag_stays_off_for_the_load(
    folder: Path, admin: User
) -> None:
    from cucumber.plants.services import register_plant
    from cucumber.plants.tests.conftest import a_plant

    commit(folder, admin)

    with pytest.raises(Refused) as caught:
        register_plant(admin, a_plant())
    assert caught.value.rule == "plants_add_off"


# -------------------------------------------------------------- AC7–AC10


def test_ac8_live_count_equals_the_latest_v2_quantity_per_sku(
    folder: Path, admin: User
) -> None:
    result = commit(folder, admin)

    assert result.committed and result.matches
    per_sku = {
        str(r[0]): as_int(r[1])
        for r in fetch_all(
            "SELECT p.sku, sum(b.live_count) FROM batches b"
            " JOIN plants p ON p.id = b.plant_id WHERE p.sku IS NOT NULL"
            " GROUP BY p.sku"
        )
    }
    assert per_sku == V2_TOTALS


def test_ac8_the_merged_batch_ends_at_zero_and_is_closed_all_others_stay_open(
    folder: Path, admin: User
) -> None:
    commit(folder, admin)

    merged = batch_of_key("PGC002/001+002/P0")
    assert live_count(merged) == 0
    statuses = {
        as_int(r[0]): str(r[1]) for r in fetch_all("SELECT id, status FROM batches")
    }
    assert statuses[merged] == "closed"
    assert {s for b, s in statuses.items() if b != merged} == {"open"}


def test_ac8_the_events_written_are_intakes_counts_corrections_and_one_close(
    folder: Path, admin: User
) -> None:
    commit(folder, admin)

    actions = {
        str(r[0]): as_int(r[1])
        for r in fetch_all("SELECT action, count(*) FROM events GROUP BY action")
    }
    # 12 Intakes; 5 two-point batches get a Count; 10 two-point + 5 one-row
    # batches get Correction(s) on the Intake and Count; 2 seed lots get none.
    assert actions == {"intake": 12, "count": 5, "correction": 15, "close": 1}


def test_ac8_every_event_is_the_admin_s_and_the_effective_dates_are_v2_s(
    folder: Path, admin: User
) -> None:
    commit(folder, admin)

    assert not Event.objects.exclude(recorded_by=admin).exists()
    assert not Event.objects.exclude(staff_id=admin.pk).exists()
    first = Event.objects.effective_events(batch_of_key("PHL001/001/P2"))
    assert [e.occurred_at.date() for e in first[:2]] == [
        date(2026, 9, 1), date(2026, 9, 15)
    ]  # fmt: skip
    one_row = Event.objects.effective_events(batch_of_key("PHL003/001/P1"))
    assert one_row[0].occurred_at.date() == date(2026, 9, 5)


def test_ac8_the_corrections_use_the_wrong_date_reason(
    folder: Path, admin: User
) -> None:
    commit(folder, admin)

    reasons = {r[0] for r in fetch_all(
        "SELECT reason_code FROM events WHERE action = 'correction'"
    )}  # fmt: skip
    assert reasons == {"correction_wrong_date"}


def test_ac9_a_seed_lot_is_one_undated_intake_in_s0_with_no_correction(
    folder: Path, admin: User
) -> None:
    commit(folder, admin)

    batch = batch_of_key("ANT001/001/P0")
    row = fetch_one(
        "SELECT stage_code, count_unit, container_type_code, live_count FROM batches"
        " WHERE id = %s", [batch],
    )  # fmt: skip
    assert row == ("S0", "seed", "disposable_cup", 8)
    assert count_of("events") and not fetch_all(
        "SELECT 1 FROM events WHERE batch_id = %s AND action <> 'intake'", [batch]
    )


def test_ac10_the_intake_note_holds_the_repeat_key_and_the_history(
    folder: Path, admin: User
) -> None:
    commit(folder, admin)

    note = str(fetch_one(
        "SELECT note FROM events WHERE action = 'intake' AND batch_id = %s",
        [batch_of_key("ALC002/001/P1")],
    )[0])  # fmt: skip
    assert note.startswith("V2 ALC002/001/P1 Pim")
    assert "2026-09-25 18" in note


def test_ac10_no_contamination_subculture_or_transfer_event_is_written(
    folder: Path, admin: User
) -> None:
    commit(folder, admin)

    assert not fetch_all(
        "SELECT 1 FROM events WHERE action IN"
        " ('contamination', 'subculture', 'transfer', 'split')"
    )


# ------------------------------------------------------------------ AC12


def test_ac12_a_refusal_on_the_last_batch_leaves_nothing_behind(
    folder: Path, admin: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = load_module.start_batch
    calls: list[int] = []

    def fails_on_the_last(*args: object, **kwargs: object) -> object:
        calls.append(1)
        if len(calls) == LOADED_BATCHES:
            raise refuse("start_qty_range")
        return real(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(load_module, "start_batch", fails_on_the_last)
    before = counts()

    with pytest.raises(Refused):
        commit(folder, admin)

    assert counts() == before  # genera, plants, skus, events: all rolled back


def test_ac12_a_wrong_final_count_rolls_everything_back(
    folder: Path, admin: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The closing check: live_count must equal the planned latest quantity."""
    real = load_module.save_operation

    def one_too_high(
        operation: uuid.UUID, by: User, entries: Sequence[NewEvent]
    ) -> Saved:
        return real(
            operation,
            by,
            [
                replace(e, counted_qty=e.counted_qty + 1)
                if e.counted_qty is not None
                else e
                for e in entries
            ],
        )

    monkeypatch.setattr(load_module, "save_operation", one_too_high)
    before = counts()

    with pytest.raises((Refused, ImportRefused)):
        commit(folder, admin)

    assert counts() == before


def test_ac12_the_run_stops_with_words_when_the_app_holds_a_write(
    folder: Path, admin: User, app_db: object
) -> None:
    """A second writer (ROW EXCLUSIVE) makes the LOCK wait, then stop: no deadlock."""
    from django.db import connection

    with connection.cursor() as cursor:
        cursor.execute("SET lock_timeout = '300ms'")
    before = counts()

    with app_db.transaction():  # type: ignore[attr-defined]
        app_db.execute("LOCK TABLE batches IN ROW EXCLUSIVE MODE")  # type: ignore[attr-defined]
        with pytest.raises(ImportRefused) as caught:
            commit(folder, admin)

    assert "Something else is writing" in str(caught.value)
    assert counts() == before


def test_ac12_two_imports_cannot_run_at_once(folder: Path, admin: User) -> None:
    """SHARE ROW EXCLUSIVE conflicts with itself: the second waits, then stops."""
    import psycopg
    from django.db import connection

    settings = connection.settings_dict
    with connection.cursor() as cursor:
        cursor.execute("SET lock_timeout = '300ms'")
    first = psycopg.connect(
        dbname=settings["NAME"], user=settings["USER"], password=settings["PASSWORD"],
        host=settings["HOST"], port=settings["PORT"], autocommit=True,
    )  # fmt: skip
    try:
        with first.transaction():
            first.execute(
                "LOCK TABLE plants, batches, events IN SHARE ROW EXCLUSIVE MODE"
            )
            with pytest.raises(ImportRefused) as caught:
                commit(folder, admin)
    finally:
        first.close()

    assert "Something else is writing" in str(caught.value)


# ------------------------------------------------------------------ AC14


def test_ac14_every_imported_event_is_reviewed_so_none_reach_the_u1_8_queue(
    folder: Path, admin: User
) -> None:
    commit(folder, admin)

    unreviewed = fetch_all(
        "SELECT e.id FROM events e WHERE e.action IN ('intake', 'count')"
        " AND NOT EXISTS (SELECT 1 FROM event_reviews r WHERE r.event_id = e.id)"
    )
    assert unreviewed == []


def test_ac14_recorded_at_is_the_run_day_not_the_v2_day(
    folder: Path, admin: User
) -> None:
    commit(folder, admin)

    days = {
        r[0]
        for r in fetch_all(
            "SELECT (recorded_at AT TIME ZONE 'Asia/Bangkok')::date FROM events"
        )
    }
    assert days == {bangkok_today()}


def test_ac14_no_rule_is_switched_off_in_the_importer_s_code() -> None:
    source = Path(load_module.__file__).parent
    code = "".join(
        p.read_text() for p in source.rglob("*.py") if "tests" not in p.parts
    )

    for banned in ("DISABLE TRIGGER", "TRUNCATE", "session_replication_role"):
        assert banned not in code, banned


def test_ac14_the_audit_trail_names_the_admin_and_the_import(
    folder: Path, admin: User
) -> None:
    mark = audit_mark()

    commit(folder, admin)

    rows = audit_rows_since(mark, "plants") + audit_rows_since(mark, "batches")
    assert rows and {r.actor_id for r in rows} == {admin.pk}
    assert {r.via for r in rows} == {"v2_import"}


# ------------------------------------------------------------------ AC13


def test_ac13_a_second_run_on_the_same_files_writes_nothing(
    folder: Path, admin: User
) -> None:
    commit(folder, admin)
    before = counts()

    second = commit(folder, admin)

    assert counts() == before
    assert second.plan.rejected == {}
    assert {o.kind for o in second.plan.outcomes.values()} <= {
        "already_imported", "merged",
    }  # fmt: skip


def test_ac13_a_changed_quantity_is_refused_as_changed_since_the_import(
    folder: Path, admin: User
) -> None:
    commit(folder, admin)
    set_cell(folder, INVENTORY, "15", "Updated Quantity", "7")  # PGC001: was 9
    before = counts()

    result = commit(folder, admin)

    assert counts() == before
    assert result.committed is False  # a plan with a refusal is printed, never loaded
    words = [o.detail for o in result.plan.rejected.values()]
    assert any("Make a new export" in w for w in words)


def test_ac13_a_new_group_is_topped_up_and_nothing_else_is_touched(
    folder: Path, admin: User
) -> None:
    commit(folder, admin)
    before = counts()
    append_row(
        folder, INVENTORY,
        ["24", "", "", "PHL003", "P2", "009", "", "0", "3", "", "", "20/10/2026",
         "M001", "Pim", "", "TRUE", "", "", "", "", "", "", "", "", ""],
    )  # fmt: skip

    commit(folder, admin)

    after = counts()
    assert after["batches"] == before["batches"] + 1
    assert after["plants"] == before["plants"]
    assert after["skus"] == before["skus"]


def test_ac13_after_go_live_a_rename_and_a_new_count_do_not_make_a_second_run_write(
    folder: Path, admin: User
) -> None:
    """Staff work (a rename, a Count) must not look like a change in the export."""
    from cucumber.core.tests.rows import as_system, update
    from cucumber.core.tests.stock import log, make_staff

    commit(folder, admin)
    plant = as_int(fetch_one("SELECT id FROM plants WHERE sku = 'PHL001'")[0])
    with as_system():
        update("plants", plant, {"full_name": "Renamed by staff"})
    tech = make_staff("tech_1", "tech")
    log(tech, batch_of_key("PHL001/001/P2"), "count", counted_qty=3)
    before = counts()

    second = commit(folder, admin)

    assert counts() == before
    assert second.plan.rejected == {}


# ------------------------------------------------------------- G4 findings


def test_g4_a_blank_staff_still_reads_back_as_the_same_repeat_key(
    folder: Path, admin: User
) -> None:
    set_cell(folder, INVENTORY, "23", "Staff", "")  # the note is "V2 key; V.2 rows 23"
    commit(folder, admin)
    before = counts()

    second = commit(folder, admin)

    assert counts() == before
    assert second.plan.rejected == {}
    assert {o.kind for o in second.plan.outcomes.values()} <= {
        "already_imported", "merged",
    }  # fmt: skip


def test_g4_a_single_row_with_initial_not_equal_to_updated_is_not_committed(
    folder: Path, admin: User
) -> None:
    set_cell(folder, INVENTORY, "6", "Initial Quantity", "9")  # Updated is 6
    before = counts()

    result = commit(folder, admin)

    assert result.committed is False  # the totals do not match: nothing written
    assert result.matches is False
    assert counts() == before


def test_g4_a_staff_count_after_go_live_does_not_stop_a_top_up(
    folder: Path, admin: User
) -> None:
    """PHL003/001/P1 is one row: its only Count is the staff's, not the import's."""
    from cucumber.core.tests.stock import log, make_staff

    commit(folder, admin)
    tech = make_staff("tech_1", "tech")
    log(tech, batch_of_key("PHL003/001/P1"), "count", counted_qty=3)
    before = counts()

    second = commit(folder, admin)

    assert second.plan.rejected == {}
    assert counts() == before


def test_g4_a_row_dated_today_loads_whatever_the_time_of_day(
    folder: Path, admin: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Noon Bangkok is later than now before about 11:55: the date is capped."""
    monkeypatch.setattr(load_module, "V2_HOUR", time(23, 59))
    today = bangkok_today().strftime("%d/%m/%Y")
    set_cell(folder, INVENTORY, "6", "Updated Date", today)  # a one-row batch
    set_cell(folder, INVENTORY, "2", "Updated Date", today)  # a Count

    result = commit(folder, admin)

    assert result.committed and result.matches
    assert count_of("batches") == LOADED_BATCHES


def test_g4_the_result_carries_the_export_it_was_loaded_from(
    folder: Path, admin: User
) -> None:
    result = commit(folder, admin)

    assert result.export.hashes[INVENTORY]  # the files this load read, for the report
    assert result.requested_commit is True
    assert dry(folder, admin).requested_commit is False


# ------------------------------------------- G4: matching what is already there


def test_g4_a_plant_staff_made_with_the_same_name_is_refused_not_adopted(
    folder: Path, admin: User
) -> None:
    from cucumber.core.tests.rows import make_plant

    make_plant(admin.pk, genus_code="PHL", full_name="Gloriosum")  # V.2 PHL001's name
    before = counts()

    result = commit(folder, admin)

    assert result.committed is False
    words = " ".join(o.detail for o in result.plan.rejected.values())
    assert "not imported" in words and "Gloriosum" in words
    assert counts() == before  # its batches were not put on the staff's plant


def test_g4_an_app_issued_sku_is_not_taken_for_the_same_v2_sku(
    folder: Path, admin: User
) -> None:
    from cucumber.core.tests.rows import issue_sku, make_plant

    app_plant = make_plant(admin.pk, genus_code="PHL", full_name="Made in the app")
    issue_sku(app_plant, "PHL002", admin.pk)  # V.2 also has a PHL002
    before = counts()

    result = commit(folder, admin)

    assert result.committed is False
    words = " ".join(o.detail for o in result.plan.rejected.values())
    assert "PHL002" in words and "not imported" in words
    assert counts() == before


def test_g4_a_collection_plant_renamed_by_staff_is_still_the_imported_one(
    folder: Path, admin: User
) -> None:
    from cucumber.core.tests.rows import as_system, update

    commit(folder, admin)
    carnosa = as_int(fetch_one("SELECT id FROM plants WHERE full_name = 'Carnosa'")[0])
    with as_system():
        update("plants", carnosa, {"full_name": "Carnosa, renamed"})
    before = counts()

    second = commit(folder, admin)

    assert counts() == before
    assert second.plan.rejected == {}
