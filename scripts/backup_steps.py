"""What the backup and restore commands work out without Docker or a network
(U0.11 design §3, §5, §6.3).

Copy and object names, the counts file, the first run of a month, the alert
text and the post-restore comparison. Standard library only: the server runs
the commands with `uv run --no-dev`.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

NIGHTLY = "nightly"  # the timer's copy
BEFORE = "before"  # the deploy's copy (Q3 c)
DAILY = "daily"  # bucket prefixes (design §3.3)
MONTHLY = "monthly"
SCRATCH_DB = "backup_check"  # where step 4 restores the copy to count it
AGE_HEADER = b"age-encryption.org/v1\n"  # how every encrypted file starts
# Row counts per table in the `public` schema: one row, one text column
# holding a JSON object. The command and the scratch-database count (psql)
# run this same text (design §6.1).
TABLE_COUNTS_SQL = ""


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
        raise NotImplementedError("U0.11 G3")


def copy_name(now: datetime, kind: str, version: str) -> str:
    """E.g. `2026-11-05-0200-nightly-2026.11.1.dump`, in Bangkok time."""
    raise NotImplementedError("U0.11 G3")


def counts_name(copy: str) -> str:
    """The counts file that goes with a copy: `….dump` → `….counts.json`."""
    raise NotImplementedError("U0.11 G3")


def object_key(prefix: str, environment: str, file_name: str) -> str:
    """E.g. `daily/cucumber-production-2026-11-05-0200-nightly-2026.11.1.dump.age`."""
    raise NotImplementedError("U0.11 G3")


def is_first_of_month(now: datetime, previous: str | None) -> bool:
    """True when `previous`, the nightly copy kept on disk, is from an earlier
    Bangkok month than `now`, or there is none."""
    raise NotImplementedError("U0.11 G3")


def counts_file(
    taken: datetime,
    version: str,
    migrations: int,
    tables: Mapping[str, int],
    last_event: Mapping[str, object] | None,
) -> str:
    """The counts file's JSON text (design §3.4); `taken` in Bangkok time."""
    raise NotImplementedError("U0.11 G3")


def read_counts(text: str) -> Counts:
    """A counts file back; ValueError in plain words when it isn't one."""
    raise NotImplementedError("U0.11 G3")


def parse_table_counts(output: str) -> dict[str, int]:
    """The JSON line `cucumber_table_counts` (or the scratch count) prints."""
    raise NotImplementedError("U0.11 G3")


def alert_text(step: str, environment: str, error: object) -> str:
    """`Backup failed at <step> on <environment>: <first line of the error>`,
    folders trimmed off any path, so no message holds more than a file name."""
    raise NotImplementedError("U0.11 G3")


def compare_counts(copy: Mapping[str, int], restored: Mapping[str, int]) -> Differences:
    raise NotImplementedError("U0.11 G3")


def difference_lines(differences: Differences) -> list[str]:
    """One plain line per difference, each naming its table."""
    raise NotImplementedError("U0.11 G3")


def check_line(restored: Mapping[str, int], differences: Differences) -> str:
    """E.g. `Restore checked: 41 tables, 0 differences, 10,030 batches`."""
    raise NotImplementedError("U0.11 G3")
