"""U1.7 AC1–AC16, design §5, F5, F7, F17: the Collection count page and its
home tile.

Contracts G2 fixed (where §5 left them open):

- Page `/batches/count/` (name `count_sheet`), steps `check`, `save`,
  `change`; posts `count-<batch id>` per row, `date`, `operation_id`, `step`,
  and `staff_id` for a reviewer. No note.
- The page is headed "Collection count" and says "{n} overdue" or "none
  overdue"; rows sit under "Lab", then "Nursery"; a row says "Never counted",
  "Overdue" and "Quarantined" when they apply.
- The check step: "{n} counts on {ISO date}", then each typed row as
  "{name} · {place}, {stage}: {before} → {counted} {unit} ({difference})",
  a count that differs marked "differs".
- Save lands on `/batches/count/?done=<operation id>` (204 + `HX-Redirect`
  for htmx): "{n} counts saved.", then "At 0 now:" with a Close link per
  batch the operation took to 0.
- A bad number is said under its row: "{name}: Type a whole number of 0 or
  more."
- Home: a "Collection count · {n} overdue" (or "· none overdue") tile for
  Tech and above.

The plant is PHL007 (Collection): `PHL007 · B001` 24 vessels in the Lab at
P2, `PHL007 · B002` 40 vessels at the Nursery at A1. PHL004 (Portfolio) is
never listed.

Red until G3: the page, the tile and the services don't exist.
"""

import re
import uuid
from datetime import datetime, time, timedelta

import pytest
import time_machine
from django.contrib.auth.models import User
from django.test import Client

from cucumber.accounts.tests.helpers import Response, redirect_target, text
from cucumber.batches.services import START_QTY_MAX
from cucumber.batches.tests.conftest import started
from cucumber.batches.tests.fixes import MINUS, client, written
from cucumber.batches.tests.test_batch_pages import HTMX, links, words
from cucumber.batches.tests.test_subculture_pages import selected
from cucumber.core.dates import BANGKOK, bangkok_today
from cucumber.core.tests.stock import live_count, log
from cucumber.core.tests.test_practice_page import error_under
from cucumber.events.counts import MAX_SHEET_ROWS
from cucumber.events.models import Event
from cucumber.events.services import close
from cucumber.events.tests.test_subculture_services import quarantined
from cucumber.plants.tests.conftest import plant_in

pytestmark = pytest.mark.django_db

SHEET = "/batches/count/"
PLANT_NAME = "Pink Princess"  # the test plant's default name
LAB_ROW = f"PHL007 · B001 ({PLANT_NAME})"
NURSERY_ROW = f"PHL007 · B002 ({PLANT_NAME})"
NOT_A_NUMBER = "Type a whole number of 0 or more."


# ------------------------------------------------------------------ helpers
def sheet_form(counts: dict[int, object], **overrides: object) -> dict[str, object]:
    return {
        "operation_id": str(uuid.uuid4()),
        "step": "save",
        "date": bangkok_today().isoformat(),
        **{f"count-{batch}": str(n) for batch, n in counts.items()},
        **overrides,
    }


def posted_names(response: Response) -> set[str]:
    found = re.findall(r'<(?:input|select|textarea)[^>]*name="([^"]+)"', text(response))
    return set(found) - {"csrfmiddlewaretoken", "q"}


def count_fields(response: Response) -> dict[str, str]:
    """Each `count-<id>` field's whole tag, by name."""
    tags = re.findall(r'<input\b[^>]*name="count-\d+"[^>]*>', text(response))
    return {re.search(r'name="(count-\d+)"', tag)[1]: tag for tag in tags}  # type: ignore[index]


def done_page(operation_id: object) -> str:
    return f"{SHEET}?done={operation_id}"


def a_month_on() -> datetime:
    """Noon in Bangkok, 35 days on: every batch counted or started today is
    overdue by then (it is due one calendar month after)."""
    return datetime.combine(bangkok_today() + timedelta(days=35), time(12), BANGKOK)


@pytest.fixture
def collection(user: int) -> int:
    return plant_in("collection", user, sku="PHL007")


@pytest.fixture
def lab(tech: User, collection: int) -> int:
    return started(tech, collection, qty=24)


@pytest.fixture
def nursery(tech: User, collection: int, lab: int) -> int:
    return started(tech, collection, location_code="nursery", stage_code="A1", qty=40)


@pytest.fixture
def portfolio_batch(tech: User, user: int) -> int:
    plant = plant_in("portfolio", user, sku="PHL004", full_name="Birkin")
    return started(tech, plant)


@pytest.fixture
def tech_client(tech: User) -> Client:
    return client(tech)


# ---------------------------------------------------------- the sheet (AC1)
def test_s5_1_the_sheet_lists_collection_batches_by_place(
    tech_client: Client, lab: int, nursery: int, portfolio_batch: int
) -> None:
    response = tech_client.get(SHEET)

    assert response.status_code == 200
    assert "no-store" in response["Cache-Control"]
    shown = words(response)
    assert "Collection count" in shown
    assert shown.index("Lab") < shown.index(LAB_ROW) < shown.index("Nursery")
    assert shown.index("Nursery") < shown.index(NURSERY_ROW)
    assert "24 vessels" in shown and "40 vessels" in shown
    assert "P2" in shown and "A1" in shown
    assert shown.count("Never counted") == 2
    assert "none overdue" in shown
    assert "PHL004" not in shown


def test_s5_2_each_row_has_a_number_field_with_the_number_keypad(
    tech_client: Client, lab: int, nursery: int, portfolio_batch: int
) -> None:
    response = tech_client.get(SHEET)

    fields = count_fields(response)
    assert set(fields) == {f"count-{lab}", f"count-{nursery}"}
    assert all('inputmode="numeric"' in tag for tag in fields.values())
    assert posted_names(response) == {
        "date",
        "operation_id",
        "step",
        *fields,
    }  # no note (F9), no Done by for a Tech (AC13)


def test_ac2_overdue_rows_are_marked_and_counted_in_the_head(
    tech: User, lab: int, nursery: int
) -> None:
    with time_machine.travel(a_month_on(), tick=False):
        shown = words(client(tech).get(SHEET))

    assert "2 overdue" in shown
    assert shown.count("Overdue") >= 2


def test_ac4_a_quarantined_batch_is_listed_and_marked(
    tech: User, tech_client: Client, lab: int
) -> None:
    held_back = quarantined(tech, lab, qty=2)

    response = tech_client.get(SHEET)

    assert f"count-{held_back}" in count_fields(response)
    assert "Quarantined" in words(response)


def test_ac11_the_date_starts_on_today(tech_client: Client, lab: int) -> None:
    assert selected(tech_client.get(SHEET), "date") == [bangkok_today().isoformat()]


# ------------------------------------------------------------ check (AC6)
def test_ac6_the_check_step_lists_only_typed_rows_and_saves_nothing(
    tech_client: Client, lab: int, nursery: int
) -> None:
    before = written()

    response = tech_client.post(SHEET, sheet_form({lab: 20, nursery: 40}, step="check"))

    assert response.status_code == 200
    shown = words(response)
    assert f"2 counts on {bangkok_today().isoformat()}" in shown
    assert f"{LAB_ROW} · Lab, P2: 24 → 20 vessels ({MINUS}4)" in shown
    assert f"{NURSERY_ROW} · Nursery, A1: 40 → 40 vessels (0)" in shown
    assert shown.count("differs") == 1
    assert "Save" in shown and "Change" in shown
    assert written() == before


def test_ac5_a_blank_row_is_not_on_the_check_step(
    tech_client: Client, lab: int, nursery: int
) -> None:
    form = sheet_form({lab: 20}, step="check") | {f"count-{nursery}": ""}

    shown = words(tech_client.post(SHEET, form))

    assert LAB_ROW in shown
    assert NURSERY_ROW not in shown.split("counts on")[-1]


def test_ac5_an_all_blank_sheet_is_said(tech_client: Client, lab: int) -> None:
    response = tech_client.post(SHEET, sheet_form({lab: ""}, step="check"))

    assert "Type at least one count." in words(response)


# ------------------------------------------------------------- save (AC7)
def test_ac7_saving_lands_on_the_done_step(
    tech_client: Client, lab: int, nursery: int
) -> None:
    form = sheet_form({lab: 20, nursery: 41})

    response = tech_client.post(SHEET, form)

    assert response.status_code == 302
    assert redirect_target(response) == (SHEET, {"done": [form["operation_id"]]})
    shown = words(tech_client.get(response["Location"]))
    assert "2 counts saved." in shown
    assert "At 0 now" not in shown
    assert (live_count(lab), live_count(nursery)) == (20, 41)


def test_s5_3_an_htmx_save_is_a_204_with_hx_redirect(
    tech_client: Client, lab: int
) -> None:
    form = sheet_form({lab: 20})

    response = tech_client.post(SHEET, form, headers=HTMX)

    assert response.status_code == 204
    assert redirect_target(response) == (SHEET, {"done": [form["operation_id"]]})


def test_ac12_a_double_tap_saves_once(tech_client: Client, lab: int) -> None:
    form = sheet_form({lab: 20})

    tech_client.post(SHEET, form)
    again = tech_client.post(SHEET, form)

    assert again.status_code == 302
    assert Event.objects.filter(action="count").count() == 1


# --------------------------------------------------------- at 0 (AC10, F7)
def test_ac10_each_batch_at_0_gets_its_own_close_link(
    tech_client: Client, lab: int, nursery: int
) -> None:
    form = sheet_form({lab: 0, nursery: 0})

    response = tech_client.post(SHEET, form, follow=True)

    assert response.redirect_chain[-1][0] == done_page(form["operation_id"])
    assert "At 0 now" in words(response)
    assert {f"/batches/{lab}/close/", f"/batches/{nursery}/close/"} <= links(response)
    assert Event.objects.filter(action="close").count() == 0  # nothing closes itself


def test_sec_l1_the_done_step_lists_only_its_own_operations_batches(
    tech: User, tech_client: Client, lab: int, nursery: int
) -> None:
    log(tech, nursery, "count", counted_qty=0)  # at 0, but not by this sheet
    form = sheet_form({lab: 0})
    tech_client.post(SHEET, form)

    response = tech_client.get(
        done_page(form["operation_id"]) + f"&batch={nursery}&count-{nursery}=0"
    )

    assert f"/batches/{lab}/close/" in links(response)
    assert f"/batches/{nursery}/close/" not in links(response)


def test_sec_l1_an_unknown_done_operation_shows_no_batch(
    tech_client: Client, lab: int
) -> None:
    response = tech_client.get(done_page(uuid.uuid4()))

    assert response.status_code == 200
    assert "At 0 now" not in words(response)


# ------------------------------------------------- refusals on a row (AC8, AC9)
@pytest.mark.parametrize(("headers", "status"), [({}, 200), (HTMX, 422)])
@pytest.mark.parametrize("typed", ["-1", "1.5", "abc"])
def test_ac8_a_bad_number_is_said_under_its_row_and_nothing_is_saved(
    tech_client: Client,
    lab: int,
    nursery: int,
    typed: str,
    headers: dict[str, str],
    status: int,
) -> None:
    before = written()

    response = tech_client.post(
        SHEET, sheet_form({lab: 20, nursery: typed}), headers=headers
    )

    assert response.status_code == status
    message = f"{NURSERY_ROW}: {NOT_A_NUMBER}"
    assert message in error_under(text(response), f"count-{nursery}")
    assert written() == before


def test_ac8_a_number_too_large_is_said_naming_the_batch(
    tech_client: Client, lab: int
) -> None:
    before = written()

    response = tech_client.post(SHEET, sheet_form({lab: START_QTY_MAX + 1}))

    assert response.status_code == 200
    assert LAB_ROW in error_under(text(response), f"count-{lab}")
    assert written() == before


@pytest.mark.parametrize(("headers", "status"), [({}, 200), (HTMX, 422)])
def test_ac9_a_batch_closed_since_the_page_loaded_is_said_under_its_row(
    tech: User,
    tech_client: Client,
    lab: int,
    nursery: int,
    headers: dict[str, str],
    status: int,
) -> None:
    log(tech, nursery, "count", counted_qty=0)
    close(uuid.uuid4(), tech, nursery)
    before = written()

    for step in ("check", "save"):
        response = tech_client.post(
            SHEET, sheet_form({lab: 20, nursery: 3}, step=step), headers=headers
        )
        assert response.status_code == status, step
        assert NURSERY_ROW in error_under(text(response), f"count-{nursery}"), step

    assert written() == before
    assert live_count(lab) == 24


def test_f5_a_posted_row_no_longer_listed_is_still_read(
    tech_client: Client, lab: int, portfolio_batch: int
) -> None:
    """Its typed number is never dropped: it is counted like any open batch."""
    tech_client.post(SHEET, sheet_form({lab: 20, portfolio_batch: 11}))

    assert (live_count(lab), live_count(portfolio_batch)) == (20, 11)


@pytest.mark.parametrize(
    "keys",
    [
        ["count-07"],
        ["count-+7"],
        ["count-٧"],  # an Arabic-Indic seven
        ["count-" + "1" * 31],
        ["count-{lab}", "count-0{lab}"],  # one batch, two keys
    ],
    ids=["leading-zero", "plus", "arabic-digit", "huge", "twice"],
)
def test_f5_a_key_that_is_not_one_plain_batch_id_is_refused(
    tech_client: Client, lab: int, keys: list[str]
) -> None:
    form = sheet_form({}) | {key.format(lab=lab): "5" for key in keys}
    before = written()

    response = tech_client.post(SHEET, form)

    assert response.status_code == 200
    assert written() == before
    assert live_count(lab) == 24


def test_f5_more_than_300_posted_rows_are_refused(
    tech_client: Client, lab: int
) -> None:
    rows = {pk: 1 for pk in range(lab + 1, lab + MAX_SHEET_ROWS + 1)}
    before = written()

    response = tech_client.post(SHEET, sheet_form({lab: 20, **rows}))

    assert "A count sheet holds at most 300 batches." in words(response)
    assert written() == before


def test_g4_blank_rows_do_not_count_towards_the_300(
    tech_client: Client, lab: int
) -> None:
    """Browsers post every empty input, so a long sheet with one number saves."""
    blanks = {pk: "" for pk in range(lab + 1, lab + MAX_SHEET_ROWS + 50)}

    response = tech_client.post(SHEET, sheet_form({lab: 20, **blanks}))

    assert "at most 300" not in words(response)
    assert live_count(lab) == 20


@pytest.mark.parametrize("days_back", [8, -1])
def test_ac11_a_date_outside_the_eight_days_is_refused(
    tech_client: Client, lab: int, days_back: int
) -> None:
    day = bangkok_today() - timedelta(days=days_back)
    before = written()

    response = tech_client.post(SHEET, sheet_form({lab: 20}, date=day.isoformat()))

    assert response.status_code == 200
    assert written() == before


# ------------------------------------------------------- Done by (AC13)
def test_ac13_a_supervisor_saves_for_a_tech(
    tech: User, supervisor: User, lab: int
) -> None:
    reviewer = client(supervisor)
    assert "staff_id" in posted_names(reviewer.get(SHEET))

    reviewer.post(SHEET, sheet_form({lab: 20}, staff_id=str(tech.pk)))

    [counted] = Event.objects.filter(action="count")
    assert (counted.staff_id, counted.recorded_by_id) == (tech.pk, supervisor.pk)


def test_ac13_a_techs_posted_done_by_is_dropped(
    tech: User, other_tech: User, tech_client: Client, lab: int
) -> None:
    tech_client.post(SHEET, sheet_form({lab: 20}, staff_id=str(other_tech.pk)))

    [counted] = Event.objects.filter(action="count")
    assert counted.staff_id in (None, tech.pk)


# ---------------------------------------------------------- roles (AC14)
@pytest.mark.parametrize("person", ["read_only", "no_role"])
def test_ac14_read_only_and_no_role_get_a_403(
    person: str, lab: int, request: pytest.FixtureRequest
) -> None:
    someone = client(request.getfixturevalue(person))
    before = written()

    assert someone.get(SHEET).status_code == 403
    assert someone.post(SHEET, sheet_form({lab: 20})).status_code == 403
    assert written() == before


# ------------------------------------------------------ the home tile (AC16)
TILE = "Collection count"


@pytest.mark.parametrize("person", ["tech", "supervisor", "admin"])
def test_ac16_tech_and_above_see_the_tile_with_the_overdue_number(
    person: str, lab: int, nursery: int, request: pytest.FixtureRequest
) -> None:
    worker = request.getfixturevalue(person)

    home = client(worker).get("/")
    with time_machine.travel(a_month_on(), tick=False):
        later = client(worker).get("/")

    assert SHEET in links(home)
    assert f"{TILE} · none overdue" in words(home)
    assert f"{TILE} · 2 overdue" in words(later)


@pytest.mark.parametrize("person", ["read_only", "no_role"])
def test_f17_read_only_and_no_role_see_no_tile_and_run_no_count(
    person: str,
    lab: int,
    request: pytest.FixtureRequest,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def must_not_run(*args: object) -> int:
        raise AssertionError("overdue_count ran for a person who can't count")

    monkeypatch.setattr("cucumber.events.counts.overdue_count", must_not_run)

    home = client(request.getfixturevalue(person)).get("/")

    assert home.status_code == 200
    assert SHEET not in links(home)
    assert TILE not in words(home)
