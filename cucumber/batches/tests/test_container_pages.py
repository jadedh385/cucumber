"""U1.11 AC2–AC8, S1–S3, design §5, §6, §11–§12: the Change container page,
and the button and "Container changes" list on the batch page.

Contracts G2 fixed (design §15): the page is `/batches/<id>/container/`
(`batch_container`). It posts `container_type`, `plants_per_vessel` (vessel
batches only), `note`, `seen_container_code` and `step` (`check`, `change`
or `save`). Done is 302 (plain) or 204 with `HX-Redirect` (htmx) to the
batch page, with "<batch> is now in <container>." A refusal is 200 with the
page, or 422 with the form for htmx. A refusal by role is the 403 page and
names nothing about the batch; a Tech past the window, or a voided batch,
gets the page with the refusal and no form.

Red until G3: no page, no button, no list.
"""

import re
import uuid

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext

from cucumber.accounts.services import anonymise
from cucumber.accounts.tests.helpers import Response, redirect_target, text
from cucumber.batches.container import change_container
from cucumber.batches.models import Batch
from cucumber.batches.pages import when_text, who_text
from cucumber.batches.tests.conftest import VOID_REASON, started
from cucumber.batches.tests.containers import (
    NEW,
    NEW_LABEL,
    NOW_IN,
    NOW_LABEL,
    WHY,
    a_change,
    container_of,
    saved_ago,
)
from cucumber.batches.tests.test_batch_pages import (
    batch_page,
    client_of,
    field_names,
    links,
    words,
)
from cucumber.core.audit import Reason
from cucumber.core.tests.rows import as_system
from cucumber.core.tests.stock import make_staff
from cucumber.core.tests.trail import (
    NO_LONGER_USED,
    audit_mark,
    audit_rows_since,
    only_row,
)
from cucumber.events.models import Event
from cucumber.events.services import close, split, void
from cucumber.references.lists import ListName
from cucumber.references.services import switch_off

pytestmark = pytest.mark.django_db

HTMX = {"HX-Request": "true"}
NAME = "PHL004 · B001"  # fix_batch
LIST_HEADING = "Container changes"
FORM_FIELDS = {"container_type", "plants_per_vessel", "note", "seen_container_code"}
# The batch page's reads before U1.11 (measured 2026-12-02, a warm client):
# one more for the list; a Tech's button reads the window once more.
BATCH_PAGE_READS = {"supervisor": 17, "tech": 15}
ADDED_READS = {"supervisor": 1, "tech": 2}


def container_page(batch: int) -> str:
    return batch_page(batch, "container")


def container_form(**overrides: object) -> dict[str, object]:
    """A valid save: Magenta box to Jar, with a reason."""
    return {
        "step": "save",
        "container_type": NEW,
        "plants_per_vessel": "",
        "note": WHY,
        "seen_container_code": NOW_IN,
        **overrides,
    }


def nothing_written(batch: int, mark: int) -> None:
    assert container_of(batch) == (NOW_IN, 5)
    assert audit_rows_since(mark, "batches") == []


def voided(by: User, batch: int) -> None:
    intake = Event.objects.get(batch_id=batch, action="intake").pk
    void(by, intake, VOID_REASON)


def options_of(response: Response, name: str) -> list[str]:
    """The option values of the select named `name`, in order."""
    found = re.search(
        rf'<select[^>]*name="{name}"[^>]*>(.*?)</select>', text(response), re.S
    )
    assert found, f"no select named {name}"
    return [value for value in re.findall(r'value="([^"]*)"', found.group(1)) if value]


@pytest.fixture
def supervisor_client(supervisor: User) -> Client:
    return client_of(supervisor)


@pytest.fixture
def tech_client(tech: User) -> Client:
    return client_of(tech)


# ----------------------------------------------------------- the form (§5)
def test_s1_the_page_says_what_it_is_in_now_and_asks_for_the_change(
    supervisor_client: Client, fix_batch: int
) -> None:
    response = supervisor_client.get(container_page(fix_batch))

    assert response.status_code == 200
    shown = words(response)
    assert NAME in shown
    assert "Change container" in shown
    assert NOW_LABEL in shown
    assert FORM_FIELDS <= field_names(response)
    assert f'value="{NOW_IN}"' in text(response)  # the hidden seen code


def test_ac5_the_list_leaves_out_the_current_and_switched_off_containers(
    admin: User, supervisor_client: Client, fix_batch: int
) -> None:
    switch_off(admin, ListName.CONTAINER_TYPES, "tray", Reason(NO_LONGER_USED))

    choices = options_of(
        supervisor_client.get(container_page(fix_batch)), "container_type"
    )

    assert NEW in choices
    assert NOW_IN not in choices
    assert "tray" not in choices


def test_ac8_the_estimate_shows_the_current_one_and_says_blank_keeps_it(
    supervisor_client: Client, fix_batch: int
) -> None:
    response = supervisor_client.get(container_page(fix_batch))

    shown = words(response)
    assert "about 5" in shown
    assert "Leave blank to keep it." in shown


def test_ac8_a_batch_not_counted_in_vessels_has_no_estimate_field(
    tech: User, supervisor_client: Client, fix_plant: int
) -> None:
    batch = started(tech, fix_plant, count_unit="plant", plants_per_vessel=None)

    response = supervisor_client.get(container_page(batch))

    assert "plants_per_vessel" not in field_names(response)


def test_s3_the_form_says_everyone_reads_the_reason(
    supervisor_client: Client, fix_batch: int
) -> None:
    shown = words(supervisor_client.get(container_page(fix_batch)))

    assert "Everyone who opens this batch can read this" in shown
    assert "Don't put personal details here." in shown


def test_f9_save_is_disabled_once_tapped(
    supervisor_client: Client, fix_batch: int
) -> None:
    response = supervisor_client.post(
        container_page(fix_batch), container_form(step="check")
    )

    assert "hx-disabled-elt" in text(response)


def test_the_page_is_never_cached(supervisor_client: Client, fix_batch: int) -> None:
    cache = supervisor_client.get(container_page(fix_batch))["Cache-Control"]

    assert "no-cache" in cache or "no-store" in cache or "max-age=0" in cache


# ---------------------------------------------------------- the check step
def test_s1_the_check_step_says_what_will_change_and_writes_nothing(
    supervisor_client: Client, fix_batch: int
) -> None:
    mark = audit_mark()

    response = supervisor_client.post(
        container_page(fix_batch),
        container_form(step="check", plants_per_vessel="6"),
    )

    assert response.status_code == 200
    shown = words(response)
    assert f"Change {NAME} from {NOW_LABEL} to {NEW_LABEL}." in shown
    assert "about 5 → 6" in shown
    assert WHY in shown
    assert "Save" in shown and "Change" in shown
    nothing_written(fix_batch, mark)


def test_the_change_button_keeps_what_was_typed(
    supervisor_client: Client, fix_batch: int
) -> None:
    response = supervisor_client.post(
        container_page(fix_batch), container_form(step="change", plants_per_vessel="6")
    )

    assert response.status_code == 200
    assert WHY in text(response)
    assert 'value="6"' in text(response)


# ----------------------------------------------------------------- saving
def test_s1_saving_lands_on_the_batch_page_with_the_done_words(
    supervisor_client: Client, fix_batch: int
) -> None:
    response = supervisor_client.post(
        container_page(fix_batch), container_form(), follow=True
    )

    assert response.redirect_chain[-1][0] == batch_page(fix_batch)
    assert f"{NAME} is now in {NEW_LABEL}." in words(response)
    assert container_of(fix_batch) == (NEW, 5)


def test_an_htmx_save_is_a_204_with_hx_redirect(
    supervisor_client: Client, fix_batch: int
) -> None:
    response = supervisor_client.post(
        container_page(fix_batch), container_form(), headers=HTMX
    )

    assert response.status_code == 204
    assert redirect_target(response)[0] == batch_page(fix_batch)


def test_f9_a_resent_save_says_it_is_already_in_it(
    supervisor_client: Client, fix_batch: int
) -> None:
    supervisor_client.post(container_page(fix_batch), container_form())
    mark = audit_mark()

    response = supervisor_client.post(container_page(fix_batch), container_form())

    assert response.status_code == 200
    assert f"This batch is already in {NEW_LABEL}." in words(response)
    assert audit_rows_since(mark, "batches") == []


def test_f9_a_stale_form_says_someone_else_changed_it(
    admin: User, supervisor_client: Client, fix_batch: int
) -> None:
    change_container(admin, fix_batch, a_change())
    mark = audit_mark()

    response = supervisor_client.post(
        container_page(fix_batch), container_form(container_type="grow_bag")
    )

    assert "This batch was changed by someone else. Check again." in words(response)
    assert audit_rows_since(mark, "batches") == []


def test_f9_check_again_after_a_stale_form_can_succeed(
    admin: User, supervisor_client: Client, fix_batch: int
) -> None:
    change_container(admin, fix_batch, a_change())
    first = supervisor_client.post(
        container_page(fix_batch), container_form(container_type="grow_bag")
    )
    seen = first.context["form"]["seen_container_code"].value()

    again = supervisor_client.post(
        container_page(fix_batch),
        container_form(container_type="grow_bag", seen_container_code=seen),
    )

    assert "This batch was changed by someone else." not in words(again)
    assert audit_rows_since(audit_mark(), "batches") == []  # checked, not saved


@pytest.mark.parametrize(
    ("posted", "said"),
    [
        ({"note": ""}, "Say why."),
        ({"note": "a" * 501}, "The note can be at most 500 characters."),
        ({"container_type": NOW_IN}, f"This batch is already in {NOW_LABEL}."),
        ({"container_type": "no_such_box"}, "Choose another."),
        ({"plants_per_vessel": "0"}, "Plants per vessel"),
    ],
    ids=["no reason", "long reason", "same", "unknown", "estimate"],
)
@pytest.mark.parametrize("step", ["check", "save"])
def test_a_refusal_is_said_on_the_page_and_nothing_written(
    supervisor_client: Client,
    fix_batch: int,
    posted: dict[str, str],
    said: str,
    step: str,
) -> None:
    mark = audit_mark()

    response = supervisor_client.post(
        container_page(fix_batch), container_form(step=step, **posted)
    )

    assert response.status_code == 200
    assert said in words(response)
    nothing_written(fix_batch, mark)


def test_an_htmx_refusal_is_a_422_with_the_form(
    supervisor_client: Client, fix_batch: int
) -> None:
    response = supervisor_client.post(
        container_page(fix_batch), container_form(note=""), headers=HTMX
    )

    assert response.status_code == 422
    assert "Say why." in words(response)


@pytest.mark.parametrize("estimate", ["abc", "1e3", "99999999999999999999", "4.5"])
def test_a_bad_estimate_is_a_field_message_not_a_500(
    supervisor_client: Client, fix_batch: int, estimate: str
) -> None:
    mark = audit_mark()

    response = supervisor_client.post(
        container_page(fix_batch), container_form(plants_per_vessel=estimate)
    )

    assert response.status_code == 200
    assert "plants_per_vessel" in field_names(response)
    nothing_written(fix_batch, mark)


def test_the_person_is_who_is_signed_in_whatever_the_form_says(
    supervisor: User, other_tech: User, supervisor_client: Client, fix_batch: int
) -> None:
    mark = audit_mark()

    supervisor_client.post(
        container_page(fix_batch),
        container_form(
            actor=other_tech.pk, created_by=other_tech.pk, staff_id=other_tech.pk
        ),
    )

    assert only_row(mark, "batches").actor_id == supervisor.pk


@pytest.mark.parametrize("step", ["check", "save"])
def test_a_post_without_its_csrf_token_is_refused(
    supervisor: User, fix_batch: int, step: str
) -> None:
    client = Client(enforce_csrf_checks=True)
    client.force_login(supervisor)
    mark = audit_mark()

    response = client.post(container_page(fix_batch), container_form(step=step))

    assert response.status_code == 403
    nothing_written(fix_batch, mark)


# ------------------------------------------------------ who may (AC2, AC3)
@pytest.mark.parametrize("person", ["tech", "supervisor", "admin"])
def test_ac2_ac9_a_worker_who_may_opens_the_page(
    person: str, fix_plant: int, request: pytest.FixtureRequest
) -> None:
    who: User = request.getfixturevalue(person)
    batch = started(who, fix_plant)

    assert client_of(who).get(container_page(batch)).status_code == 200


@pytest.mark.parametrize("method", ["get", "check", "save"])
@pytest.mark.parametrize("person", ["other_tech", "read_only", "no_role"])
def test_ac3_others_get_the_403_page_naming_nothing_about_the_batch(
    person: str,
    method: str,
    admin: User,
    fix_batch: int,
    request: pytest.FixtureRequest,
) -> None:
    voided(admin, fix_batch)  # even this, they are not told
    client = client_of(request.getfixturevalue(person))
    mark = audit_mark()

    if method == "get":
        response = client.get(container_page(fix_batch))
    else:
        response = client.post(container_page(fix_batch), container_form(step=method))

    assert response.status_code == 403
    shown = words(response)
    assert NAME not in shown
    assert NOW_LABEL not in shown
    assert "voided" not in shown.lower()
    assert audit_rows_since(mark, "batches") == []


@pytest.mark.parametrize("method", ["get", "check"])
def test_ac2_a_tech_past_the_window_is_told_before_filling_the_form(
    tech_client: Client, fix_batch: int, method: str
) -> None:
    saved_ago(fix_batch)

    if method == "get":
        response = tech_client.get(container_page(fix_batch))
    else:
        response = tech_client.post(
            container_page(fix_batch), container_form(step="check")
        )

    assert response.status_code == 200
    assert "The 10 minutes to change this have passed." in words(response)
    assert "note" not in field_names(response)


def test_ac2_a_tech_past_the_window_saving_is_refused(
    tech_client: Client, fix_batch: int
) -> None:
    saved_ago(fix_batch)
    mark = audit_mark()

    response = tech_client.post(container_page(fix_batch), container_form())

    assert "The 10 minutes to change this have passed." in words(response)
    nothing_written(fix_batch, mark)


def test_ac1_a_voided_batch_s_page_says_so_and_has_no_form(
    admin: User, supervisor_client: Client, fix_batch: int
) -> None:
    voided(admin, fix_batch)

    response = supervisor_client.get(container_page(fix_batch))

    assert "This batch is voided, so its container can't be changed." in words(response)
    assert "note" not in field_names(response)


def test_an_unknown_batch_is_404(supervisor_client: Client) -> None:
    assert supervisor_client.get(container_page(999_999)).status_code == 404


# ------------------------------------------------- the batch page's button
BUTTON = {
    # who, how long ago the batch was saved, voided -> shown
    "the tech who saved it, now": ("tech", False, False, True),
    "the tech who saved it, late": ("tech", True, False, False),
    "another tech": ("other_tech", False, False, False),
    "read only": ("read_only", False, False, False),
    "a supervisor, late": ("supervisor", True, False, True),
    "an admin, late": ("admin", True, False, True),
    "a supervisor, voided": ("supervisor", False, True, False),
}


@pytest.mark.parametrize("case", BUTTON)
def test_ac3_the_button_shows_only_to_those_who_may(
    case: str, admin: User, fix_batch: int, request: pytest.FixtureRequest
) -> None:
    person, is_late, is_voided, shown = BUTTON[case]
    if is_late:
        saved_ago(fix_batch)
    if is_voided:
        voided(admin, fix_batch)

    page = client_of(request.getfixturevalue(person)).get(batch_page(fix_batch))

    assert page.status_code == 200
    assert (container_page(fix_batch) in links(page)) is shown


def test_q5_a_closed_batch_offers_the_button_too(
    tech: User, supervisor_client: Client, fix_batch: int
) -> None:
    split(uuid.uuid4(), tech, fix_batch, 12, "sold on")
    close(uuid.uuid4(), tech, fix_batch)

    page = supervisor_client.get(batch_page(fix_batch))

    assert container_page(fix_batch) in links(page)


# --------------------------------------------- the list on the batch page (AC6)
def test_ac6_no_list_until_a_change_is_made(
    supervisor_client: Client, fix_batch: int
) -> None:
    assert LIST_HEADING not in words(supervisor_client.get(batch_page(fix_batch)))


@pytest.mark.parametrize("reader", ["read_only", "tech", "supervisor"])
def test_ac6_s3_every_reader_sees_the_change_who_when_and_why(
    reader: str, supervisor: User, fix_batch: int, request: pytest.FixtureRequest
) -> None:
    mark = audit_mark()
    change_container(supervisor, fix_batch, a_change(estimate=6))
    row = only_row(mark, "batches")

    shown = words(client_of(request.getfixturevalue(reader)).get(batch_page(fix_batch)))

    assert LIST_HEADING in shown
    assert f"{NOW_LABEL} → {NEW_LABEL}" in shown
    assert "about 5 → 6 each" in shown
    assert who_text(supervisor) in shown
    assert when_text(row.at) in shown
    assert WHY in shown


def test_ac6_the_newest_change_is_listed_first(
    supervisor: User, admin: User, fix_batch: int
) -> None:
    change_container(supervisor, fix_batch, a_change())
    change_container(admin, fix_batch, a_change(code="tray", seen=NEW, reason="Moved"))

    shown = words(client_of(supervisor).get(batch_page(fix_batch)))

    assert shown.index(f"{NEW_LABEL} → Tray") < shown.index(
        f"{NOW_LABEL} → {NEW_LABEL}"
    )


def test_ac6_an_anonymised_person_reads_as_former_staff(
    fix_plant: int, supervisor_client: Client
) -> None:
    mali = make_staff("mali", "supervisor")
    batch = started(mali, fix_plant)
    change_container(mali, batch, a_change())

    anonymise(User.objects.get(pk=mali.pk))

    assert f"Former staff #{mali.pk}" in words(supervisor_client.get(batch_page(batch)))


def test_a_change_with_no_note_reads_no_reason_recorded(
    supervisor_client: Client, fix_batch: int
) -> None:
    with as_system():
        Batch.objects.filter(pk=fix_batch).update(container_type_id=NEW)

    assert "(no reason recorded)" in words(supervisor_client.get(batch_page(fix_batch)))


def test_a_switched_off_container_still_reads_by_its_label(
    admin: User, supervisor: User, supervisor_client: Client, fix_batch: int
) -> None:
    change_container(supervisor, fix_batch, a_change())
    switch_off(admin, ListName.CONTAINER_TYPES, NOW_IN, Reason(NO_LONGER_USED))

    assert f"{NOW_LABEL} → {NEW_LABEL}" in words(
        supervisor_client.get(batch_page(fix_batch))
    )


@pytest.mark.parametrize(
    "reason", ["<script>alert(1)</script>", "Jar &amp; lid", "{{ x }} and {% now %}"]
)
def test_a_reason_is_shown_as_typed_never_as_markup(
    supervisor: User, supervisor_client: Client, fix_batch: int, reason: str
) -> None:
    change_container(supervisor, fix_batch, a_change(reason=reason))

    page = supervisor_client.get(batch_page(fix_batch))

    assert reason in words(page)  # unescaped back to what was typed
    assert "<script>alert(1)" not in text(page)


# ------------------------------------------------------------ reads (§11 #13)
def reads(client: Client, address: str) -> int:
    with CaptureQueriesContext(connection) as captured:
        assert client.get(address).status_code == 200
    return len(captured.captured_queries)


@pytest.mark.parametrize("person", ["supervisor", "tech"])
def test_the_batch_page_reads_the_list_in_one_more_query(
    person: str, supervisor: User, fix_batch: int, request: pytest.FixtureRequest
) -> None:
    client = client_of(request.getfixturevalue(person))
    client.get(batch_page(fix_batch))  # warm: the session and the like
    none_yet = reads(client, batch_page(fix_batch))
    for code, seen in [(NEW, NOW_IN), ("tray", NEW), ("grow_bag", "tray")]:
        change_container(supervisor, fix_batch, a_change(code=code, seen=seen))

    assert none_yet == BATCH_PAGE_READS[person] + ADDED_READS[person]
    assert reads(client, batch_page(fix_batch)) == none_yet


def test_another_tech_reading_the_page_saves_nothing_new(
    other_tech: User, fix_batch: int
) -> None:
    """Opening the batch page (and its button check) writes nothing."""
    mark = audit_mark()

    client_of(other_tech).get(batch_page(fix_batch))

    assert audit_rows_since(mark) == []
