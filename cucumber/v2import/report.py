"""The reconciliation report (U1.10a design §4.4).

One Markdown file the Owner signs. Every value printed comes from the export,
so each goes through `_cell`: Markdown punctuation is escaped and a line break
cannot start a new line. It is meant to be read as text.
"""

import os
import re
from dataclasses import dataclass
from pathlib import Path

from cucumber.plants.models import PlantSource
from cucumber.v2import.export import HOYA, INVENTORY, PLANTS, Export, label_of
from cucumber.v2import.load import ImportRefused, Result

REHEARSAL_LINE = (
    "Dry run: rules that need rows to exist are proved only by the rehearsal"
    " on a production restore (G5)."
)
LINE_BREAKS = re.compile(r"[\r\n]+")
# Markdown punctuation a name could use to make a link, a tag or a table cell.
ESCAPED = str.maketrans({c: "\\" + c for c in "\\|`<>&[]!"})
REFUSED_RUN = "Real run: refused, nothing written"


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
    resolved = path.resolve()
    if resolved.is_relative_to(repo_root.resolve()) or resolved.exists():
        raise ImportRefused(
            "--report: not inside the repo, and the file must not exist."
        )
    return resolved


def reserve_report(path: Path) -> None:
    """Make the file now, empty and private, before anything is loaded.

    `O_EXCL`: never an existing file. A bad folder stops the run here, not after
    a commit, and the report holds business data and host details (mode 0600).
    """
    try:
        os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    except OSError as error:
        raise ImportRefused(
            f"--report: cannot make the file ({error.strerror})."
        ) from error


def write_report(path: Path, text: str) -> None:
    """Fill the file `reserve_report` made."""
    path.write_text(text, encoding="utf-8")


def run_label(result: Result) -> str:
    if result.committed:
        return "Real run"
    return REFUSED_RUN if result.requested_commit else "Dry run"


def _cell(value: object) -> str:
    return LINE_BREAKS.sub(" ", str(value)).translate(ESCAPED)


def _row(*values: object) -> str:
    return "| " + " | ".join(_cell(v) for v in values) + " |"


def render(result: Result, export: Export, facts: RunFacts) -> str:
    """The Markdown report; every printed value has `|`, backticks, newlines escaped."""
    skus = (
        {(INVENTORY, r.no): r.sku for r in export.inventory}
        | {(PLANTS, p.row): p.sku for p in export.plants}
        | {(HOYA, h.row): h.sku for h in export.hoya}
    )
    sections = (
        _header(result, export, facts),
        _totals(result),
        _second_proof(result),
        _outcomes(result, skus),
        _lists(result, skus),
    )
    return "\n\n".join("\n".join(lines) for lines in sections) + "\n"


def _header(result: Result, export: Export, facts: RunFacts) -> list[str]:
    lines = [
        "# V.2 import report",
        "",
        _row("Run", run_label(result)),
        "| --- | --- |",
        _row("Database", facts.database),
        _row("Admin", facts.admin),
        _row("When", facts.when),
        _row("Run by", f"{facts.os_user} on {facts.host}"),
        _row("Code", facts.git_commit),
        _row("Backup", facts.backup or "none (dry run)"),
        *(_row(f"SHA-256 {name}", digest) for name, digest in export.hashes.items()),
    ]
    if not result.requested_commit:
        lines += ["", REHEARSAL_LINE]
    return lines


def _totals(result: Result) -> list[str]:
    """Per SKU: the V.2 total, Cucumber's, and the difference (AC16)."""
    v2 = sum(t.v2_total for t in result.totals)
    cucumber = sum(t.cucumber_total for t in result.totals)
    verdict = (
        "Every total matches."
        if result.matches
        else "**Unexplained difference: the run is not signed.**"
    )
    return [
        "## Per SKU",
        "",
        "| SKU | V.2 | Cucumber | Difference |",
        "| --- | --- | --- | --- |",
        *(
            _row(t.label, t.v2_total, t.cucumber_total, t.cucumber_total - t.v2_total)
            for t in result.totals
        ),
        _row("Totals", v2, cucumber, cucumber - v2),
        "",
        verdict,
    ]


def _second_proof(result: Result) -> list[str]:
    """Each batch's last event equals the latest V.2 quantity (AC16)."""
    return [
        "## Second proof, per batch",
        "",
        "| Batch | Latest V.2 | Last event |",
        "| --- | --- | --- |",
        *(_row(b.key, b.v2_latest, b.final_qty) for b in result.plan.batches),
    ]


Skus = dict[tuple[str, int], str]  # (file, row) -> the row's SKU


def _outcomes(result: Result, skus: Skus) -> list[str]:
    """Every row read, with what happened to it (AC2)."""
    order = {INVENTORY: 0, PLANTS: 1, HOYA: 2}
    keys = sorted(result.plan.outcomes, key=lambda k: (order.get(k[0], 3), k[1]))
    return [
        "## Every row",
        "",
        "| File | Row | SKU | Outcome | Detail |",
        "| --- | --- | --- | --- | --- |",
        *(
            _row(label_of(f), n, skus.get((f, n), ""), o.kind, o.detail)
            for (f, n) in keys
            for o in (result.plan.outcomes[(f, n)],)
        ),
    ]


def _lists(result: Result, skus: Skus) -> list[str]:
    plan = result.plan
    merged = [(k, o) for k, o in plan.outcomes.items() if o.kind == "merged"]
    bought = [p for p in plan.plants if p.source == PlantSource.PURCHASE]
    hoya = [p for p in plan.plants if p.genus_code == "HYA"]
    return [
        "## Renamed",
        *(
            f"- {_cell(p.v2_sku)}: {_cell(p.renamed_from)} → {_cell(p.name)}"
            for p in plan.plants
            if p.renamed_from is not None
        ),  # fmt: skip
        "",
        "## Merged",
        *(
            f"- {_cell(skus.get((f, n)))} ({label_of(f)} row {n}): {_cell(o.detail)}"
            for (f, n), o in merged
            if o.detail != "the plant note"
        ),  # fmt: skip
        "",
        "## Skipped (ended at 0, kept in the plant note)",
        *(
            f"- {_cell(skus.get((f, n)))} (Inventory row {n})"
            for (f, n), o in merged
            if o.detail == "the plant note"
        ),  # fmt: skip
        "",
        "## Genera added",
        *(f"- {_cell(g.code)} {_cell(g.name)}" for g in plan.genera_to_add),
        "",
        "## Bought, awaiting a Zoho link",
        *(f"- {_cell(p.v2_sku)} {_cell(p.name)}" for p in bought),
        "",
        f"Hoya loaded with no stock: {len(hoya)}.",
    ]
