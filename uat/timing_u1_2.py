"""U1.2 G5 timing: the plant status moves at 10× data.

Reuses U0.10a's loader and page timer (`uat/timing_u0_10a.py`). Same set-up:
`DB_NAME=cucumber_timing`, migrated, then from the repo root

    PYTHONPATH=.:uat .venv/bin/python uat/timing_u1_2.py

The loader makes every plant a Candidate. This turns the first `RUNS` into
Collection plants with a source (to promote) and times Retire on the next `RUNS`
Candidates, one plant per run, since a move can be made only once.
"""

import sys

import timing_u0_10a as t  # noqa: E402
from django.db import connection  # noqa: E402
from django.urls import reverse  # noqa: E402

from cucumber.core.audit import SYSTEM, audited  # noqa: E402
from cucumber.plants.lifecycle import Move, StatusChange, change_status, preview_sku  # noqa: E402
from cucumber.plants.models import Plant, PlantStatus  # noqa: E402
from cucumber.references.models import Reason, ReasonList  # noqa: E402
from scripts import timing_10x as base  # noqa: E402
from scripts import timing_login as login  # noqa: E402

RUNS = 30


def ready_for_promoting() -> list[int]:
    ids = list(
        Plant.objects.filter(status=PlantStatus.CANDIDATE)
        .order_by("pk")
        .values_list("pk", flat=True)[: RUNS + 1]
    )
    with audited(SYSTEM, via=base.LOADED_BY):  # the audit trigger wants a name
        base.run_sql(
            "UPDATE plants SET status = 'collection', source = 'gift' "
            "WHERE id = ANY(%s)",
            [ids[: RUNS + 1]],
        )
    return ids


def new_candidates(owner_id: int) -> list[int]:
    """Plants with no batch, since Retire refuses a plant with an open one."""
    with audited(SYSTEM, via=base.LOADED_BY):
        base.run_sql(
            "INSERT INTO plants (genus_code, full_name, status, created_by) "
            "SELECT %s, 'Retire plant ' || n, 'candidate', %s "
            "FROM generate_series(1, %s) AS n",
            [base.GENUS, owner_id, RUNS],
        )
    return list(
        Plant.objects.filter(full_name__startswith="Retire plant ")
        .order_by("pk")
        .values_list("pk", flat=True)
    )


def move_row(name: str, ids: list[int], make) -> str:  # type: ignore[no-untyped-def]
    summary = base.timed(lambda n: make(ids[n]), RUNS)
    return f"| {name} | {summary.median:.1f} ms | {summary.p95:.1f} ms |"


def main() -> None:
    base.check_database(connection.settings_dict["NAME"])
    scale, login_scale = base.Scale(), login.LoginScale()
    with connection.cursor() as cursor:
        cursor.execute("SET statement_timeout = 0")
        base.load(scale)
        accounts = login.load(login_scale)
        cursor.execute(f"SET statement_timeout = '{t.STATEMENT_LIMIT_SECONDS}s'")
    admin = accounts[0]  # accounts[0] is the Admin
    ids = ready_for_promoting()
    to_promote, to_retire = ids[1:], new_candidates(admin.pk)
    sample = ids[0]  # promoted-ready, never moved: for the page rows
    reason = Reason.objects.filter(applies_to=ReasonList.RETIRE, active=True).first()
    if reason is None:
        raise SystemExit("No active Retire reason; migrate first")

    def promote(plant_id: int) -> None:
        plant = Plant.objects.get(pk=plant_id)
        change_status(
            admin,
            plant_id,
            StatusChange(
                Move.PROMOTE, PlantStatus.COLLECTION, previewed_sku=preview_sku(plant)
            ),
        )

    def retire(plant_id: int) -> None:
        change_status(
            admin,
            plant_id,
            StatusChange(
                Move.RETIRE,
                PlantStatus.CANDIDATE,
                note="timing",
                reason_code=reason.code,
            ),
        )

    slowest = t.Slowest()
    page_rows = ["| Page, as | Queries | Median | p95 |", "|---|--:|--:|--:|"]
    with connection.execute_wrapper(slowest):
        client = login.log_in(admin)
        for name, url in (
            ("Plant page", f"/plants/{sample}/"),
            ("Promote page", reverse("plant_move", args=[sample, "promote"])),
            ("Retire page", reverse("plant_move", args=[sample, "retire"])),
        ):
            page_rows.append(t.page_row(slowest, client, f"{name}, admin", url))
        move_rows = [
            "| Move | Median | p95 |",
            "|---|--:|--:|",
            move_row("Promote (issues an SKU)", to_promote, promote),
            move_row("Retire", to_retire, retire),
        ]
    sys.stdout.write(
        "## Pages\n\n"
        + "\n".join(page_rows)
        + "\n\n## Moves (one plant each)\n\n"
        + "\n".join(move_rows)
        + f"\n\n## Slowest statements (the limit is {t.STATEMENT_LIMIT_SECONDS} s)\n\n"
        + f"{slowest.table()}\n"
    )


if __name__ == "__main__":
    main()
