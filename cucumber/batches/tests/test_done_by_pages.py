"""U1.4b AC16, design §5.5, Q1 a: "Done by" on every page that saves work.

The five log pages, Start, Split and Close. A Supervisor or Admin sees a
choice of active staff whose role may log work, first "Me"; a Tech's form has
no field and is always saved as themselves. The field is `staff_id`.

Red until G3: no form has the field, and the services take no `staff_id`.
"""

import uuid

import pytest
from django.contrib.auth.models import User

from cucumber.batches.tests.fixes import client, said, written
from cucumber.batches.tests.test_batch_pages import (
    batch_page,
    close_form,
    field_names,
    split_form,
    start_form,
    start_page,
    words,
)
from cucumber.batches.tests.test_log_pages import ACTIONS, log_form
from cucumber.core.tests.stock import live_count, switch_off
from cucumber.events.entries import LogEntry, log_entry
from cucumber.events.models import Event

pytestmark = pytest.mark.django_db

PAGES = [*ACTIONS, "split", "close", "start"]


def page_of(name: str, batch: int, plant: int) -> str:
    return start_page(plant) if name == "start" else batch_page(batch, name)


def form_of(name: str) -> dict[str, object]:
    if name == "start":
        return start_form()
    if name == "split":
        return split_form(2)
    if name == "close":
        return close_form()
    return log_form(name, 1)


@pytest.fixture
def empty_batch(tech: User, fix_batch: int) -> int:
    """PHL004 · B001 taken to 0, so Close is possible; Split needs units too."""
    log_entry(
        uuid.uuid4(), tech, fix_batch, LogEntry("out", 12, reason_code="out_given_away")
    )
    return fix_batch


def target(name: str, fix_batch: int, empty_batch: int) -> int:
    return empty_batch if name == "close" else fix_batch


# ---------------------------------------------------------- who sees the field
@pytest.mark.parametrize("name", PAGES)
@pytest.mark.parametrize("person", ["supervisor", "admin"])
def test_ac16_a_reviewer_sees_done_by_on_every_page_that_saves_work(
    name: str,
    person: str,
    fix_batch: int,
    fix_plant: int,
    empty_batch: int,
    request: pytest.FixtureRequest,
) -> None:
    who = request.getfixturevalue(person)

    response = client(who).get(
        page_of(name, target(name, fix_batch, empty_batch), fix_plant)
    )

    assert "staff_id" in field_names(response)


@pytest.mark.parametrize("name", PAGES)
def test_ac16_a_tech_has_no_done_by_field(
    name: str, tech: User, fix_batch: int, fix_plant: int, empty_batch: int
) -> None:
    response = client(tech).get(
        page_of(name, target(name, fix_batch, empty_batch), fix_plant)
    )

    assert response.status_code == 200
    assert "staff_id" not in field_names(response)


def test_s5_5_the_choice_is_me_first_then_active_workers_by_name(
    supervisor: User,
    tech: User,
    other_tech: User,
    read_only: User,
    deactivated_tech: User,
    fix_batch: int,
) -> None:
    page = client(supervisor).get(batch_page(fix_batch, "out")).content.decode()
    choice = page[page.index('name="staff_id"') :]
    choice = choice[: choice.index("</select>")]
    options = [o.split("<")[0].strip() for o in choice.split(">")[1:] if o.strip()]

    assert options[0] == "Me"
    assert {"tech_1", "tech_2", "supervisor_1"} <= set(options)
    assert not {"viewer_1", "tech_off"} & set(options)
    assert options[1:] == sorted(options[1:], key=str.casefold)


# -------------------------------------------------------------------- saving
@pytest.mark.parametrize("name", [*ACTIONS, "split", "close"])
def test_ac16_a_supervisor_logs_work_done_by_a_tech(
    name: str,
    supervisor: User,
    tech: User,
    fix_batch: int,
    fix_plant: int,
    empty_batch: int,
) -> None:
    batch = target(name, fix_batch, empty_batch)
    form = form_of(name) | {"staff_id": str(tech.pk)}
    before = set(Event.objects.values_list("pk", flat=True))

    client(supervisor).post(page_of(name, batch, fix_plant), form)

    made = Event.objects.exclude(pk__in=before)
    assert made.exists(), name
    assert {(e.staff_id, e.recorded_by_id) for e in made} == {(tech.pk, supervisor.pk)}


def test_ac16_start_done_by_a_tech(
    supervisor: User, tech: User, fix_plant: int
) -> None:
    client(supervisor).post(start_page(fix_plant), start_form(staff_id=str(tech.pk)))

    made = Event.objects.filter(action="intake", batch__plant_id=fix_plant).latest("pk")
    assert (made.staff_id, made.recorded_by_id) == (tech.pk, supervisor.pk)


def test_ac16_me_or_nothing_saves_the_supervisor(
    supervisor: User, fix_batch: int
) -> None:
    for chosen in ["", str(supervisor.pk)]:
        form = log_form("out", 1) | {"staff_id": chosen}
        client(supervisor).post(batch_page(fix_batch, "out"), form)

    saved = Event.objects.filter(batch_id=fix_batch, action="out")
    assert {(e.staff_id, e.recorded_by_id) for e in saved} == {
        (supervisor.pk, supervisor.pk)
    }


def test_ac16_a_techs_posted_staff_id_is_dropped_and_saved_as_the_tech(
    tech: User, other_tech: User, fix_batch: int
) -> None:
    form = log_form("out", 1) | {"staff_id": str(other_tech.pk)}

    client(tech).post(batch_page(fix_batch, "out"), form)

    [saved] = Event.objects.filter(batch_id=fix_batch, action="out")
    assert (saved.staff_id, saved.recorded_by_id) == (tech.pk, tech.pk)


# ------------------------------------------------------------------- refusals
@pytest.mark.parametrize("who", ["read_only", "no_role", "switched_off"])
def test_ac16_a_stale_or_unlisted_pick_is_refused_under_the_field(
    who: str,
    supervisor: User,
    other_tech: User,
    fix_batch: int,
    request: pytest.FixtureRequest,
) -> None:
    named = request.getfixturevalue(who) if who != "switched_off" else other_tech
    if who == "switched_off":
        switch_off(named)
    before = written()

    for step in ["check", "save"]:
        form = log_form("out", 1, step=step) | {"staff_id": str(named.pk)}
        response = client(supervisor).post(batch_page(fix_batch, "out"), form)
        assert said(response, "staff_not_active"), step

    assert written() == before
    assert live_count(fix_batch) == 12


def test_ac16_the_check_step_says_who_did_it_when_it_is_not_you(
    supervisor: User, tech: User, fix_batch: int
) -> None:
    form = log_form("out", 1, step="check") | {"staff_id": str(tech.pk)}

    response = client(supervisor).post(batch_page(fix_batch, "out"), form)

    assert "Done by tech_1." in words(response)


def test_ac16_the_check_step_is_silent_when_it_is_you(
    supervisor: User, fix_batch: int
) -> None:
    form = log_form("out", 1, step="check") | {"staff_id": ""}

    response = client(supervisor).post(batch_page(fix_batch, "out"), form)

    assert "Done by" not in words(response)
