"""`manage.py import_v2`: the one-time V.2 history import (U1.10a design §5).

Thin: it parses the arguments, checks who and where before anything is read,
and calls `v2import`. Any refusal or unexplained difference is a
`CommandError`, so the exit code is non-zero (AC16).
"""

import getpass
import socket
import subprocess
from datetime import date
from pathlib import Path
from typing import Any

from django.conf import settings
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import connection
from django.utils import timezone

from cucumber.core.dates import BANGKOK, bangkok_today
from cucumber.core.refusals import Refused
from cucumber.v2import.export import ExportRefused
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
    reserve_report,
    run_label,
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
        today = bangkok_today()  # once: a midnight cannot split one run
        admin, report = self._checked(options, commit)
        try:
            result = self._run(options, admin, today, commit)
        except BaseException:
            report.unlink(missing_ok=True)  # or the same name could not be used again
            raise
        facts = _facts(options["admin"], options["backup"])
        text = render(result, result.export, facts)
        try:
            write_report(report, text)
        except OSError as error:  # after a commit: the report must not be lost
            self.stderr.write(f"Could not write {report} ({error}). Report follows.")
            self.stdout.write(text)
        self.stdout.write(_summary(result, report))
        if result.plan.rejected or not result.matches:
            raise CommandError(f"Not loaded or not matching: see {report}.")

    def _checked(self, options: dict[str, Any], commit: bool) -> tuple[User, Path]:
        """Who, where and the report file, all checked before anything is read."""
        try:
            admin = check_admin(options["admin"])
            report = check_report_path(Path(options["report"]), Path(settings.BASE_DIR))
            if commit and not options["backup"]:
                raise ImportRefused(NO_BACKUP)
            check_owner_role()
            if commit:
                check_app_stopped()
            reserve_report(report)
        except ImportRefused as refused:
            raise CommandError(str(refused)) from refused
        return admin, report

    def _run(
        self, options: dict[str, Any], admin: User, today: date, commit: bool
    ) -> Result:
        try:
            return run_import(Path(options["export"]), admin, today, commit=commit)
        except ImportRefused as refused:
            raise CommandError(str(refused)) from refused
        except ExportRefused as refused:
            raise CommandError("\n".join(e.words for e in refused.errors)) from refused
        except Refused as refused:  # a house rule, on --commit (design §6)
            raise CommandError(refused.message) from refused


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
    plan = result.plan
    return (
        f"{run_label(result)}: {len(plan.plants)} plants, {len(plan.batches)} batches,"
        f" {len(plan.rejected)} rows rejected,"
        f" totals {'match' if result.matches else 'DO NOT match'}.\n"
        f"Report: {report}"
    )
