"""`manage.py import_v2`: the one-time V.2 history import (U1.10a design §5).

Thin: it parses the arguments, checks who and where before anything is read,
and calls `v2import`. Any refusal or unexplained difference is a
`CommandError`, so the exit code is non-zero (AC16).
"""

import getpass
import socket
import subprocess
from pathlib import Path
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import connection
from django.utils import timezone

from cucumber.core.dates import BANGKOK, bangkok_today
from cucumber.core.refusals import Refused
from cucumber.v2import.export import ExportRefused, read_export
from cucumber.v2import.load import (
    ImportRefused,
    Result,
    check_admin,
    check_app_stopped,
    check_owner_role,
)
from cucumber.v2import.load import run_import as run_import  # tests replace it
from cucumber.v2import.report import (
    RunFacts,
    check_report_path,
    render,
    write_report,
)

NO_BACKUP = "--commit needs --backup NAME: the backup taken just before the run."


class Command(BaseCommand):
    help = "Read the V.2 export, print the reconciliation; write only with --commit."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--export", required=True)
        parser.add_argument("--as", dest="admin", required=True)
        parser.add_argument("--report", required=True)
        parser.add_argument("--commit", action="store_true")
        parser.add_argument("--backup")

    def handle(self, *args: Any, **options: Any) -> None:
        commit: bool = options["commit"]
        folder = Path(options["export"])
        try:
            admin = check_admin(options["admin"])
            report = check_report_path(Path(options["report"]), Path(settings.BASE_DIR))
            if commit and not options["backup"]:
                raise ImportRefused(NO_BACKUP)
            check_owner_role()
            if commit:
                check_app_stopped()
            result = run_import(folder, admin, bangkok_today(), commit=commit)
            export = read_export(folder, bangkok_today())
        except ImportRefused as refused:
            raise CommandError(str(refused)) from refused
        except ExportRefused as refused:
            raise CommandError("\n".join(e.words for e in refused.errors)) from refused
        except Refused as refused:  # a house rule, on --commit (design §6)
            raise CommandError(refused.message) from refused
        facts = _facts(admin.username, options["backup"])
        write_report(report, render(result, export, facts))
        self.stdout.write(_summary(result, report))
        if result.plan.rejected or not result.matches:
            raise CommandError(f"Not loaded or not matching: see {report}.")


def _facts(admin: str, backup: str | None) -> RunFacts:
    return RunFacts(
        database=str(connection.settings_dict["NAME"]),
        admin=admin,
        os_user=getpass.getuser(),
        host=socket.gethostname(),
        git_commit=_git_commit(),
        backup=backup,
        when=timezone.now().astimezone(BANGKOK).strftime("%Y-%m-%d %H:%M Bangkok"),
    )


def _git_commit() -> str:
    """The code's commit; a server image has no `.git`, so the runbook says it."""
    try:
        found = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],  # noqa: S607 (git on PATH)
            capture_output=True,
            text=True,
            check=True,
            cwd=settings.BASE_DIR,
        )
    except (OSError, subprocess.CalledProcessError):
        return "unknown (no git here; see the runbook)"
    return found.stdout.strip()


def _summary(result: Result, report: Path) -> str:
    run = "Real run" if result.committed else "Dry run"
    plan = result.plan
    return (
        f"{run}: {len(plan.plants)} plants, {len(plan.batches)} batches,"
        f" {len(plan.rejected)} rows rejected,"
        f" totals {'match' if result.matches else 'DO NOT match'}.\n"
        f"Report: {report}"
    )
