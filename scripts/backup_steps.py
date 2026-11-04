"""What the backup and restore commands work out without Docker or a network
(U0.11 design §3, §5, §6.3).

Copy and object names, the counts file, the first run of a month, the alert
text and the post-restore comparison. Standard library only: the server runs
the commands with `uv run --no-dev`.
"""

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

from scripts.next_version import BANGKOK

NIGHTLY = "nightly"  # the timer's copy
BEFORE = "before"  # the deploy's copy (Q3 c)
DAILY = "daily"  # bucket prefixes (design §3.3)
MONTHLY = "monthly"
SCRATCH_DB = "backup_check"  # where step 4 restores the copy to count it
AGE_HEADER = b"age-encryption.org/v1\n"  # how every encrypted file starts
# Row counts per table in the `public` schema: one row, one text column
# holding a JSON object. The command and the scratch-database count (psql)
# run this same text (design §6.1).
TABLE_COUNTS_SQL = (
    "SELECT json_object_agg('public.' || tablename, (xpath('/row/c/text()', "
    "query_to_xml(format('SELECT count(*) AS c FROM %I.%I', schemaname, tablename), "
    "false, true, '')))[1]::text::bigint ORDER BY tablename)::text "
    "FROM pg_tables WHERE schemaname = 'public'"
)
# The newest event, for the re-entry list after a restore (design §3.4); a
# row_to_json object, or no row at all on an empty database.
LAST_EVENT_SQL = (
    "SELECT row_to_json(newest)::text FROM (SELECT id, to_char(recorded_at AT TIME "
    "ZONE 'Asia/Bangkok', 'YYYY-MM-DD\"T\"HH24:MI:SS\"+07:00\"') AS recorded_at "
    "FROM events ORDER BY id DESC LIMIT 1) AS newest"
)
# A folder in front of a file name: `/Users/sawat/cucumber/x.dump` -> `x.dump`.
# Not after a colon or slash, so a URL keeps its look.
FOLDERS = re.compile(r"(?<![^\s`'\"(=])(?:/[^/\s`'\"]+)+/(?=[^/\s`'\"])")


@dataclass(frozen=True)
class Counts:
    """The counts file stored with a copy (design §3.4)."""

    taken: str
    version: str
    migrations: int
    tables: dict[str, int]
    last_event: dict[str, object] | None


@dataclass(frozen=True)
class Differences:
    """How a restored database differs from the counts of its copy."""

    missing: tuple[str, ...]  # in the copy, not in the restore
    extra: tuple[str, ...]  # in the restore, not in the copy
    changed: tuple[tuple[str, int, int], ...]  # table, copy, restored

    @property
    def none(self) -> bool:
        return not (self.missing or self.extra or self.changed)


def _bangkok(now: datetime) -> datetime:
    if now.utcoffset() is None:
        raise ValueError("`now` must carry a time zone, e.g. datetime.now(UTC)")
    return now.astimezone(BANGKOK)


def copy_name(now: datetime, kind: str, version: str) -> str:
    """E.g. `2026-11-05-0200-nightly-2026.11.1.dump`, in Bangkok time.

    A deploy's copy (`before`) is named as `scripts.deploy.backup_name` does.
    """
    return f"{_bangkok(now):%Y-%m-%d-%H%M}-{kind}-{version}.dump"


def copy_version(copy: str) -> str:
    """The version in a copy's name (it may hold hyphens, e.g. `main-3f2a9c1`)."""
    return copy.removesuffix(".dump").split("-", 5)[5]


def counts_name(copy: str) -> str:
    return copy.removesuffix(".dump") + ".counts.json"


def object_key(prefix: str, environment: str, file_name: str) -> str:
    """Where a plain file's encrypted twin goes in the bucket (design §3.2)."""
    return f"{prefix}/cucumber-{environment}-{file_name}.age"


def is_first_of_month(now: datetime, previous: str | None) -> bool:
    """True when the last nightly copy is not from this Bangkok month."""
    return previous is None or previous[:7] != f"{_bangkok(now):%Y-%m}"


def counts_file(
    taken: datetime,
    version: str,
    migrations: int,
    tables: Mapping[str, int],
    last_event: Mapping[str, object] | None,
) -> str:
    return json.dumps(
        {
            "taken": _bangkok(taken).replace(microsecond=0).isoformat(),
            "version": version,
            "migrations": migrations,
            "tables": dict(tables),
            "last_event": None if last_event is None else dict(last_event),
        },
        indent=2,
    )


def _whole_numbers(tables: object) -> dict[str, int]:
    if not isinstance(tables, dict) or not all(
        isinstance(rows, int) and not isinstance(rows, bool) and rows >= 0
        for rows in tables.values()
    ):
        raise ValueError("table counts must be a JSON object of whole numbers")
    return tables


def read_counts(text: str) -> Counts:
    """Parse a counts file; anything else is a ValueError in plain words."""
    try:
        document = json.loads(text)
        last_event = document["last_event"]
        if last_event is not None and not isinstance(last_event, dict):
            raise ValueError
        return Counts(
            taken=str(document["taken"]),
            version=str(document["version"]),
            migrations=int(document["migrations"]),
            tables=_whole_numbers(document["tables"]),
            last_event=last_event,
        )
    except (ValueError, TypeError, KeyError):
        raise ValueError("That is not a counts file made by the backup.") from None


def parse_table_counts(output: str) -> dict[str, int]:
    """The last line `psql` or the command printed, as table -> rows."""
    lines = output.strip().splitlines()
    if not lines:
        raise ValueError("No table counts were printed.")
    return _whole_numbers(json.loads(lines[-1]))


def alert_text(step: str, environment: str, error: object) -> str:
    """One line for Discord: the step and the tool's first line, no folders."""
    first_line = (str(error).strip().splitlines() or [""])[0]
    return f"Backup failed at {step} on {environment}: {FOLDERS.sub('', first_line)}"


def compare_counts(copy: Mapping[str, int], restored: Mapping[str, int]) -> Differences:
    return Differences(
        missing=tuple(sorted(set(copy) - set(restored))),
        extra=tuple(sorted(set(restored) - set(copy))),
        changed=tuple(
            (table, copy[table], restored[table])
            for table in sorted(set(copy) & set(restored))
            if copy[table] != restored[table]
        ),
    )


def difference_lines(differences: Differences) -> list[str]:
    lines = {
        table: f"{table}: copy {was}, restored {now}"
        for table, was, now in differences.changed
    }
    lines |= {
        table: f"{table}: missing in the restore" for table in differences.missing
    }
    lines |= {table: f"{table}: not in the copy" for table in differences.extra}
    return [lines[table] for table in sorted(lines)]


def check_line(restored: Mapping[str, int], differences: Differences) -> str:
    count = len(difference_lines(differences))
    noun = "difference" if count == 1 else "differences"
    batches = restored.get("public.batches", 0)
    return (
        f"Restore checked: {len(restored)} tables, {count} {noun}, {batches:,} batches"
    )
