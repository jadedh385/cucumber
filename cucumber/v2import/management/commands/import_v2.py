"""`manage.py import_v2`: the one-time V.2 history import (U1.10a design §5)."""

from typing import Any

from django.core.management.base import BaseCommand, CommandParser

from cucumber.v2import.load import run_import as run_import  # tests replace it

NOT_BUILT = "U1.10a G3"


class Command(BaseCommand):
    help = "Read the V.2 export, print the reconciliation; write only with --commit."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--export", required=True)
        parser.add_argument("--as", dest="admin", required=True)
        parser.add_argument("--report", required=True)
        parser.add_argument("--commit", action="store_true")
        parser.add_argument("--backup")

    def handle(self, *args: Any, **options: Any) -> None:
        raise NotImplementedError(NOT_BUILT)
