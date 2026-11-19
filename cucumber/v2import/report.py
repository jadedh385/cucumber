"""The reconciliation report (U1.10a design §4.4)."""

from dataclasses import dataclass
from pathlib import Path

from cucumber.v2import.export import Export
from cucumber.v2import.load import Result

NOT_BUILT = "U1.10a G3"


@dataclass(frozen=True)
class RunFacts:
    """What the header records about who ran it, where and from what."""

    database: str
    admin: str
    os_user: str
    host: str
    git_commit: str
    backup: str | None
    when: str


def check_report_path(path: Path, repo_root: Path) -> Path:
    """Resolved; refused if under the repo or if the file exists."""
    raise NotImplementedError(NOT_BUILT)


def render(result: Result, export: Export, facts: RunFacts) -> str:
    """The Markdown report; every printed value has `|`, backticks, newlines escaped."""
    raise NotImplementedError(NOT_BUILT)


def write_report(path: Path, text: str) -> None:
    """Opened `x`: never overwrites."""
    raise NotImplementedError(NOT_BUILT)
