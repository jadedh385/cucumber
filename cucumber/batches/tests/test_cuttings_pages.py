"""U5.11 AC2, AC4–AC9, AC11, design F2–F7, §5, §6: cuttings on the pages and in
the growth figures.

The parent is `fix_batch`, PHL004 · B001: 12 vessels, Lab at P2. The form
takes 0 and makes 3 new batches of 10 plants.

Red until G3: the form asks for 1 or more, so nothing with 0 taken saves.
"""

import uuid
from datetime import timedelta

import pytest
from django.contrib.auth.models import User
from django.test import Client

from cucumber.accounts.tests.helpers import Response, text
from cucumber.batches.growth import factor_cells, factors
from cucumber.batches.metrics import By
from cucumber.batches.models import Batch
from cucumber.batches.tests.conftest import started
from cucumber.batches.tests.fixes import (
    client,
    correct_form,
    event_page,
    void_form,
    written,
)
from cucumber.batches.tests.growth_measured import ALL_TIME, jars, subcultured
from cucumber.batches.tests.measured import table
from cucumber.batches.tests.test_batch_pages import (
    HTMX,
    batch_page,
    field_names,
    words,
)
from cucumber.batches.tests.test_metric_pages import METRICS
from cucumber.batches.tests.test_subculture_pages import history, sub_form
from cucumber.core.dates import bangkok_today
from cucumber.core.tests.stock import days_ago, live_count, log
from cucumber.core.tests.test_practice_page import error_under
from cucumber.events.models import Event
from cucumber.events.tests.test_cuttings import cuttings, logged
from cucumber.events.tests.test_subculture_services import run_session

pytestmark = pytest.mark.django_db

HELP = "0 if the plants stay in this batch, for example when you cut tops."
NONE_TAKEN = "No units were taken, so none can be contaminated."
NOTHING = "The batch would hold nothing when cuttings were taken from it."
NONE_CONTAMINATED = {"thrown": "", "thrown_reason": "", "kept": ""}


def cut_form(**overrides: object) -> dict[str, object]:
    values = {"taken": "0", "children": "3", "per_child": "10", **NONE_CONTAMINATED}
    return sub_form(**(values | overrides))


@pytest.fixture
def tech_client(tech: User) -> Client:
    return client(tech)


def post(who: Client, batch: int, **overrides: object) -> Response:
    return who.post(batch_page(batch, "subculture"), cut_form(**overrides), follow=True)


def cut_on(batch: int) -> int:
    return Event.objects.get(batch_id=batch, action="subculture").pk


# ---------------------------------------------- the field (AC4, AC11, F10)
def test_ac11_the_field_says_when_to_type_0(
    tech_client: Client, fix_batch: int
) -> None:
    assert HELP in words(tech_client.get(batch_page(fix_batch, "subculture")))


@pytest.mark.parametrize("typed", ["-1", "", "x"])
def test_ac4_a_bad_units_taken_says_0_or_more(
    tech_client: Client, fix_batch: int, typed: str
) -> None:
    before = written()

    response = post(tech_client, fix_batch, taken=typed)

    assert "Enter a whole number, 0 or more." in error_under(text(response), "taken")
    assert written() == before


def test_f10_in_each_new_batch_still_says_1_or_more(
    tech_client: Client, fix_batch: int
) -> None:
    before = written()

    response = post(tech_client, fix_batch, per_child="0")

    page = text(response)
    assert "Enter a whole number, 1 or more." in error_under(page, "per_child")
    assert 'id="id_taken_error"' not in page
    assert written() == before


# ----------------------------------------------------- refusals (AC2, F3)
@pytest.mark.parametrize(("headers", "status"), [({}, 200), (HTMX, 422)])
@pytest.mark.parametrize(
    ("field", "typed"),
    [
        ("thrown", {"thrown": "1", "thrown_reason": "contamination_fungal"}),
        ("kept", {"kept": "1"}),
    ],
)
def test_ac2_a_contaminated_number_is_refused_under_its_own_field(
    tech_client: Client,
    fix_batch: int,
    field: str,
    typed: dict[str, str],
    headers: dict[str, str],
    status: int,
) -> None:
    before = written()

    response = tech_client.post(
        batch_page(fix_batch, "subculture"), cut_form(**typed), headers=headers
    )

    assert response.status_code == status
    page = text(response)
    assert NONE_TAKEN in error_under(page, field)
    assert 'id="id_taken_error"' not in page
    assert written() == before


@pytest.mark.parametrize("step", ["check", "save"])
def test_f3_cuttings_from_an_empty_batch_are_refused_under_units_taken(
    tech: User, tech_client: Client, fix_batch: int, step: str
) -> None:
    log(tech, fix_batch, "out", qty_out=12)
    before = written()

    response = post(tech_client, fix_batch, step=step)

    assert NOTHING in error_under(text(response), "taken")
    assert written() == before


# ------------------------------------------------- the check step and Save (AC5)
@pytest.mark.parametrize(
    ("children", "made"),
    [
        ("1", "1 new batch from PHL004 · B002, 10 plants each, Jar, M001, P1."),
        ("3", "3 new batches from PHL004 · B002, 10 plants each, Jar, M001, P1."),
    ],
)
def test_ac5_the_check_step_says_the_parent_keeps_its_units(
    tech_client: Client, fix_batch: int, children: str, made: str
) -> None:
    before = written()

    response = post(tech_client, fix_batch, step="check", children=children)

    assert (
        "Cuttings from PHL004 · B001: no units taken."
        f" PHL004 · B001 keeps its 12 vessels. {made}"
    ) in words(response)
    assert written() == before


def test_ac1_saving_lands_on_the_parent_with_its_count_unchanged(
    tech_client: Client, fix_batch: int
) -> None:
    response = post(tech_client, fix_batch)

    assert (
        "Subculture saved. PHL004 · B002–B004 made. PHL004 · B001 holds 12 vessels."
    ) in words(response)
    assert live_count(fix_batch) == 12


# ---------------------------------------------------------- history (AC6)
def test_ac6_the_parent_shows_no_units_out(tech_client: Client, fix_batch: int) -> None:
    shown = history(post(tech_client, fix_batch))

    assert "Subculture — M001" in shown
    assert "−0" not in shown
    page = words(tech_client.get(event_page(cut_on(fix_batch))))
    assert "Quantity —" in page


def test_ac6_a_new_batch_names_the_session(tech_client: Client, fix_batch: int) -> None:
    post(tech_client, fix_batch)
    child = Batch.objects.filter(parent_batch_id=fix_batch).earliest("id")

    shown = history(tech_client.get(batch_page(child.pk)))

    assert "+10 plants" in shown and "Subculture of PHL004 · B001" in shown


# ----------------------------------------------------------- growth (AC7, F4)
def test_ac7_cuttings_are_left_out_of_the_factor_but_count_as_output(
    tech: User, supervisor: User, fix_plant: int
) -> None:
    parent = jars(tech, fix_plant, days=28)
    for _ in range(5):
        subcultured(tech, parent, used=2, children=2, per_child=3)
    ordinary = factors(supervisor, ALL_TIME)
    [output] = table(supervisor, By.OUTPUT)

    subcultured(tech, parent, used=0, children=4, per_child=5)

    assert len(ordinary) == 5
    assert factors(supervisor, ALL_TIME) == ordinary
    assert factor_cells(factors(supervisor, ALL_TIME)) == factor_cells(ordinary)
    [now] = table(supervisor, By.OUTPUT)
    assert now.made == output.made + 20


def test_s5_the_multiplication_notes_say_cuttings_are_left_out(
    supervisor: User,
) -> None:
    shown = words(client(supervisor).get(METRICS, {"by": "factor"}))

    assert "Sessions with 0 units taken (cuttings) are left out." in shown


# ---------------------------------------------- Void and Correct pages (AC8, AC9)
def test_l5_the_void_check_step_gives_the_cut_no_quantity(
    tech: User, supervisor: User, fix_batch: int
) -> None:
    run_session(tech, fix_batch, cuttings())

    response = client(supervisor).post(
        event_page(cut_on(fix_batch), "void"), void_form(step="check")
    )

    shown = words(response)
    assert "This voids 4 entries" in shown
    assert "the Subculture of PHL004 · B001 (—)" in shown


def test_ac9_the_correct_page_offers_the_date_and_no_quantity(
    tech: User, supervisor: User, fix_batch: int
) -> None:
    run_session(tech, fix_batch, cuttings())

    response = client(supervisor).get(event_page(cut_on(fix_batch), "correct"))

    assert field_names(response) == {"date", "note", "operation_id", "step"}


def date_fix(days: int) -> dict[str, object]:
    day = (bangkok_today() - timedelta(days=days)).isoformat()
    form = correct_form(0, date=day)
    return {name: value for name, value in form.items() if name != "qty"}


def test_ac9_a_date_fix_saves_from_the_page(
    tech: User, supervisor: User, fix_plant: int
) -> None:
    batch = started(tech, fix_plant, occurred_at=days_ago(5, 9))
    run_session(tech, batch, cuttings(occurred_at=days_ago(2, 9)))
    cut = cut_on(batch)

    response = client(supervisor).post(event_page(cut, "correct"), date_fix(3))

    assert response.status_code == 302
    [now] = [e for e in Event.objects.effective_events(batch) if e.id == cut]
    assert (now.occurred_at, now.qty_out) == (days_ago(3, 9), 0)


def test_f3_a_date_fix_to_before_the_batch_began_is_refused_naming_the_cut(
    tech: User, supervisor: User, fix_plant: int
) -> None:
    batch = started(tech, fix_plant, occurred_at=days_ago(3, 9))
    run_session(tech, batch, cuttings(occurred_at=days_ago(2, 9)))
    before = written()

    response = client(supervisor).post(
        event_page(cut_on(batch), "correct"), date_fix(5)
    )

    refusal = error_under(text(response), "date")
    assert NOTHING in refusal
    assert "First: Subculture of " in refusal
    assert written() == before


def test_f3_a_backdated_count_page_names_the_cut(
    tech: User, tech_client: Client, fix_plant: int
) -> None:
    """The Count log page: 0 found before the cut."""
    batch = started(tech, fix_plant, occurred_at=days_ago(5, 9))
    logged(tech, batch, "count", 12, days_ago(4, 9))
    run_session(tech, batch, cuttings(occurred_at=days_ago(1, 23)))
    form = {
        "operation_id": str(uuid.uuid4()),
        "step": "save",
        "qty": "0",
        "note": "",
        "date": (bangkok_today() - timedelta(days=3)).isoformat(),
    }
    before = written()

    response = tech_client.post(batch_page(batch, "count"), form)

    shown = words(response)
    assert NOTHING in shown and "First: Subculture of " in shown
    assert written() == before
