"""U0.11: what the backup and restore work out on their own (design §3-§6, §9).

Names in Bangkok time, the counts file, the first run of a month, alert
text, and the comparison behind the post-restore check (AC10).
"""

import json
from datetime import UTC, datetime

import pytest

from scripts.backup_steps import (
    BEFORE,
    DAILY,
    MONTHLY,
    NIGHTLY,
    alert_text,
    check_line,
    compare_counts,
    copy_name,
    counts_file,
    counts_name,
    difference_lines,
    is_first_of_month,
    object_key,
    parse_table_counts,
    read_counts,
)
from scripts.deploy import backup_name

VERSION = "2026.11.1"
TWO_AM = datetime(2026, 11, 4, 19, 0, 7, tzinfo=UTC)  # 02:00:07 on 5 Nov in Bangkok
NIGHTLY_COPY = f"2026-11-05-0200-nightly-{VERSION}.dump"
TABLES = {"public.batches": 10030, "public.events": 214876, "public.plants": 0}
LAST_EVENT = {"id": 214876, "recorded_at": "2026-11-04T18:44:02+07:00"}


# ----------------------------------------------------------------- names
def test_a_nightly_copy_is_named_by_bangkok_time_and_version() -> None:
    assert copy_name(TWO_AM, NIGHTLY, VERSION) == NIGHTLY_COPY


@pytest.mark.parametrize(
    ("utc", "day"),
    [
        (datetime(2026, 11, 4, 16, 59, tzinfo=UTC), "2026-11-04-2359"),
        (datetime(2026, 11, 4, 17, 0, tzinfo=UTC), "2026-11-05-0000"),
    ],
)
def test_the_date_turns_at_bangkok_midnight(utc: datetime, day: str) -> None:
    assert copy_name(utc, NIGHTLY, VERSION) == f"{day}-nightly-{VERSION}.dump"


def test_a_deploy_copy_keeps_the_name_the_deploy_gives_it() -> None:
    assert copy_name(TWO_AM, BEFORE, VERSION) == backup_name(TWO_AM, VERSION)


def test_a_time_without_a_zone_is_refused() -> None:
    with pytest.raises(ValueError, match="time zone"):
        copy_name(datetime(2026, 11, 5, 2, 0), NIGHTLY, VERSION)  # noqa: DTZ001


def test_the_counts_file_is_named_after_its_copy() -> None:
    assert counts_name(NIGHTLY_COPY) == f"2026-11-05-0200-nightly-{VERSION}.counts.json"


@pytest.mark.parametrize("prefix", [DAILY, MONTHLY])
def test_an_object_key_holds_prefix_environment_date_and_version(prefix: str) -> None:
    key = object_key(prefix, "production", NIGHTLY_COPY)

    assert key == f"{prefix}/cucumber-production-{NIGHTLY_COPY}.age"


# ------------------------------------------------------- first of a month
@pytest.mark.parametrize(
    ("now", "previous", "first"),
    [
        (TWO_AM, None, True),
        (TWO_AM, f"2026-10-31-0200-nightly-{VERSION}.dump", True),
        (TWO_AM, f"2026-11-04-0200-nightly-{VERSION}.dump", False),
        (TWO_AM, f"2025-11-30-0200-nightly-{VERSION}.dump", True),
        # 01:00 on 1 Nov in Bangkok is still 31 Oct in UTC.
        (
            datetime(2026, 10, 31, 18, 0, tzinfo=UTC),
            f"2026-10-31-0200-nightly-{VERSION}.dump",
            True,
        ),
    ],
)
def test_the_first_run_of_a_bangkok_month_is_found_from_the_last_copy(
    now: datetime, previous: str | None, first: bool
) -> None:
    assert is_first_of_month(now, previous) is first


# ------------------------------------------------------------ counts file
def test_the_counts_file_has_the_shape_of_design_3_4() -> None:
    text = counts_file(TWO_AM, VERSION, 41, TABLES, LAST_EVENT)

    assert json.loads(text) == {
        "taken": "2026-11-05T02:00:07+07:00",
        "version": VERSION,
        "migrations": 41,
        "tables": TABLES,
        "last_event": LAST_EVENT,
    }


def test_a_counts_file_reads_back_as_written() -> None:
    counts = read_counts(counts_file(TWO_AM, VERSION, 41, TABLES, None))

    assert counts.taken == "2026-11-05T02:00:07+07:00"
    assert counts.version == VERSION
    assert counts.migrations == 41
    assert counts.tables == TABLES
    assert counts.last_event is None


@pytest.mark.parametrize(
    "text",
    [
        "not json",
        "[]",
        json.dumps({"taken": "x", "version": VERSION, "migrations": 41}),
        json.dumps(
            {"taken": "x", "version": VERSION, "migrations": 41, "tables": [],
             "last_event": None}
        ),
        json.dumps(
            {"taken": "x", "version": VERSION, "migrations": 41,
             "tables": {"public.batches": "many"}, "last_event": None}
        ),
        json.dumps(
            {"taken": "x", "version": VERSION, "migrations": 41,
             "tables": {"public.batches": -1}, "last_event": None}
        ),
    ],
)  # fmt: skip
def test_anything_but_a_counts_file_is_refused_in_plain_words(text: str) -> None:
    with pytest.raises(ValueError, match="counts file"):
        read_counts(text)


def test_table_counts_are_read_from_the_last_line_printed() -> None:
    output = "some notice\n" + json.dumps(TABLES) + "\n"

    assert parse_table_counts(output) == TABLES


@pytest.mark.parametrize(
    "output", ["", "[1, 2]", '{"public.batches": "3"}', '{"public.batches": true}']
)
def test_table_counts_that_are_not_whole_numbers_are_refused(output: str) -> None:
    with pytest.raises(ValueError):
        parse_table_counts(output)


# ----------------------------------------------------------------- alerts
def test_an_alert_names_the_step_and_the_environment() -> None:
    text = alert_text("upload", "production", RuntimeError("no network"))

    assert text == "Backup failed at upload on production: no network"


def test_an_alert_has_only_the_first_line_of_the_error() -> None:
    error = RuntimeError("pg_dump: error: connection failed\nDETAIL: row 7 is 'Jar'")

    text = alert_text("dump", "production", error)

    assert (
        text == "Backup failed at dump on production: pg_dump: error: connection failed"
    )


def test_an_alert_trims_folders_off_paths() -> None:
    error = RuntimeError(
        "`age -r age1x -o /Users/sawat/cucumber/production/backups/"
        f"{NIGHTLY_COPY}.age /Users/sawat/cucumber/production/backups/"
        f"{NIGHTLY_COPY}` failed: no space left on device"
    )

    text = alert_text("encrypt", "production", error)

    assert "/Users/" not in text
    assert "sawat" not in text
    assert f"{NIGHTLY_COPY}.age" in text
    assert text.endswith("failed: no space left on device")


# ------------------------------------------------- the post-restore check
COPY = {"public.batches": 3, "public.events": 7, "public.plants": 2}


def test_an_untouched_round_trip_has_no_differences() -> None:
    differences = compare_counts(COPY, dict(COPY))

    assert differences.none
    assert difference_lines(differences) == []
    assert (
        check_line(COPY, differences)
        == "Restore checked: 3 tables, 0 differences, 3 batches"
    )


def test_a_table_missing_from_the_restore_is_named() -> None:
    restored = {name: rows for name, rows in COPY.items() if name != "public.plants"}

    differences = compare_counts(COPY, restored)

    assert not differences.none
    assert differences.missing == ("public.plants",)
    assert difference_lines(differences) == ["public.plants: missing in the restore"]


def test_one_row_short_names_the_table_and_both_counts() -> None:
    differences = compare_counts(COPY, {**COPY, "public.events": 6})

    assert differences.changed == (("public.events", 7, 6),)
    assert difference_lines(differences) == ["public.events: copy 7, restored 6"]


def test_a_table_the_copy_does_not_list_is_named_as_extra() -> None:
    differences = compare_counts(COPY, {**COPY, "public.photos": 0})

    assert differences.extra == ("public.photos",)
    assert difference_lines(differences) == ["public.photos: not in the copy"]


def test_differences_are_listed_by_table_name() -> None:
    restored = {"public.batches": 2, "public.events": 6, "public.zebra": 1}

    lines = difference_lines(compare_counts(COPY, restored))

    assert lines == [
        "public.batches: copy 3, restored 2",
        "public.events: copy 7, restored 6",
        "public.plants: missing in the restore",
        "public.zebra: not in the copy",
    ]


def test_the_check_line_counts_differences_and_groups_thousands() -> None:
    copy = {**COPY, "public.batches": 10030}
    restored = {**copy, "public.events": 6}

    line = check_line(restored, compare_counts(copy, restored))

    assert line == "Restore checked: 3 tables, 1 difference, 10,030 batches"
