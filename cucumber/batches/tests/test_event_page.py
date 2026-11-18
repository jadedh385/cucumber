"""U1.4b §5.2, §5.6, AC17, AC18: the event page, and the history that links to it.

The event page shows an entry's facts and, only where they would be allowed,
a Void and a Correct button (U1.3 §5.2: no button that always refuses). The
history links each row to its event page, says who did it and who entered it,
and marks entries a Supervisor or Admin hasn't checked.

Red until G3: the page and the history's new columns don't exist yet.
"""

import uuid

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.test.utils import CaptureQueriesContext

from cucumber.batches.tests.conftest import NOT_WORKERS
from cucumber.batches.tests.fixes import (
    VOID_REASON,
    aged,
    client,
    event_page,
)
from cucumber.batches.tests.test_batch_pages import batch_page, links, words
from cucumber.events.entries import LogEntry, log_entry
from cucumber.events.models import Event
from cucumber.events.reviews import review
from cucumber.events.services import close, correct, void

pytestmark = pytest.mark.django_db

FIX_REASON = "correction_wrong_quantity"


def void_link(event: int) -> str:
    return event_page(event, "void")


def correct_link(event: int) -> str:
    return event_page(event, "correct")


# ------------------------------------------------------------------- the facts
def test_s5_2_the_event_page_shows_its_facts(
    tech: User, fix_out: int, fix_batch: int
) -> None:
    shown = words(client(tech).get(event_page(fix_out)))

    assert "PHL004 · B001" in shown
    assert "Out" in shown and "3 vessels" in shown
    assert "Done by tech_1" in shown
    assert "Entered by" not in shown


def test_uf3_the_event_page_names_the_plant(fix_out: int, tech: User) -> None:
    event = Event.objects.select_related("batch__plant__genus").get(pk=fix_out)
    plant = event.batch.plant

    shown = words(client(tech).get(event_page(fix_out)))

    assert f"{plant.genus.name} {plant.full_name}" in shown


def test_uf3_the_medium_shows_only_when_the_entry_has_one(
    tech: User, fix_out: int, fix_batch: int
) -> None:
    start = Event.objects.filter(batch_id=fix_batch).order_by("id")[0]
    assert start.media_code_id == "M001"

    assert "Medium" in words(client(tech).get(event_page(start.pk)))
    assert "Medium" not in words(client(tech).get(event_page(fix_out)))


def test_s5_2_an_entry_done_for_someone_says_who_entered_it(
    tech: User, supervisor: User, fix_batch: int
) -> None:
    entry = LogEntry("count", 8, staff_id=tech.pk)
    [event] = log_entry(uuid.uuid4(), supervisor, fix_batch, entry).event_ids

    shown = words(client(supervisor).get(event_page(event)))

    assert "Done by tech_1" in shown
    assert "Entered by supervisor_1" in shown


def test_ac17_a_reviewer_sees_not_checked_then_who_checked_it(
    supervisor: User, admin: User, fix_out: int
) -> None:
    """U1.8 AC11 (F18): "Checked by NAME, DATE" replaces "Checked: yes"."""
    assert "Not checked" in words(client(supervisor).get(event_page(fix_out)))

    review(supervisor, Event.objects.get(pk=fix_out).operation_id)

    assert "Checked by supervisor_1" in words(client(admin).get(event_page(fix_out)))


@pytest.mark.parametrize("person", ["tech", "read_only"])
def test_ac17_everyone_else_sees_no_checked_line(
    person: str, fix_out: int, request: pytest.FixtureRequest
) -> None:
    shown = words(client(request.getfixturevalue(person)).get(event_page(fix_out)))

    assert "Checked" not in shown


def test_s5_2_a_voided_entry_says_who_voided_it_and_why(
    supervisor: User, fix_out: int
) -> None:
    void(supervisor, fix_out, VOID_REASON)

    shown = words(client(supervisor).get(event_page(fix_out)))

    assert "Voided on" in shown and "supervisor_1" in shown and "Wrong batch" in shown


def test_s5_2_a_corrected_entry_says_so(supervisor: User, fix_out: int) -> None:
    correct(supervisor, fix_out, FIX_REASON, qty_out=2)

    assert "Corrected on" in words(client(supervisor).get(event_page(fix_out)))


# -------------------------------------------------------------------- buttons
def test_d07_a_tech_sees_void_on_their_own_entry_with_the_ten_minute_line(
    tech: User, fix_out: int
) -> None:
    response = client(tech).get(event_page(fix_out))

    assert void_link(fix_out) in links(response)
    assert correct_link(fix_out) not in links(response)
    assert "You can void your own entry for 10 minutes after saving." in words(response)


def test_s5_2_at_eleven_minutes_the_tech_has_no_button(
    tech: User, fix_out: int
) -> None:
    aged(fix_out)

    response = client(tech).get(event_page(fix_out))

    assert void_link(fix_out) not in links(response)


def test_s5_2_another_tech_has_no_button(other_tech: User, fix_out: int) -> None:
    response = client(other_tech).get(event_page(fix_out))

    assert response.status_code == 200
    assert void_link(fix_out) not in links(response)


@pytest.mark.parametrize("person", ["supervisor", "admin"])
def test_s5_2_a_reviewer_sees_both_buttons_on_a_techs_entry(
    person: str, fix_out: int, request: pytest.FixtureRequest
) -> None:
    response = client(request.getfixturevalue(person)).get(event_page(fix_out))

    assert {void_link(fix_out), correct_link(fix_out)} <= links(response)


def test_s5_2_a_supervisor_has_no_correct_button_on_their_own_entry(
    supervisor: User, fix_batch: int
) -> None:
    [event] = log_entry(
        uuid.uuid4(),
        supervisor,
        fix_batch,
        LogEntry("out", 1, reason_code="out_given_away"),
    ).event_ids

    response = client(supervisor).get(event_page(event))

    assert void_link(event) in links(response)  # an Undo, inside ten minutes
    assert correct_link(event) not in links(response)
    aged(event)
    assert void_link(event) not in links(client(supervisor).get(event_page(event)))


def test_s5_2_the_admin_may_fix_a_supervisors_own_entry(
    admin: User, supervisor: User, fix_batch: int
) -> None:
    [event] = log_entry(
        uuid.uuid4(),
        supervisor,
        fix_batch,
        LogEntry("out", 1, reason_code="out_given_away"),
    ).event_ids
    aged(event)

    response = client(admin).get(event_page(event))

    assert {void_link(event), correct_link(event)} <= links(response)


def test_s5_2_read_only_sees_the_page_and_no_buttons(
    read_only: User, fix_out: int
) -> None:
    response = client(read_only).get(event_page(fix_out))

    assert response.status_code == 200
    assert not {void_link(fix_out), correct_link(fix_out)} & links(response)


def test_f6_a_close_has_void_for_a_reviewer_and_no_correct(
    tech: User, supervisor: User, fix_batch: int, fix_out: int
) -> None:
    from cucumber.events.entries import LogEntry as Entry

    log_entry(
        uuid.uuid4(), tech, fix_batch, Entry("out", 9, reason_code="out_given_away")
    )
    [closing] = close(uuid.uuid4(), tech, fix_batch).event_ids

    response = client(supervisor).get(event_page(closing))

    assert void_link(closing) in links(response)
    assert correct_link(closing) not in links(response)


def test_f11_a_void_row_has_no_buttons_a_correction_row_has_void(
    supervisor: User, other_supervisor: User, fix_out: int
) -> None:
    [fix] = correct(supervisor, fix_out, FIX_REASON, qty_out=2).event_ids
    [voiding] = void(supervisor, fix, VOID_REASON).event_ids

    on_void_row = client(other_supervisor).get(event_page(voiding))
    assert not {void_link(voiding), correct_link(voiding)} & links(on_void_row)

    second = correct(supervisor, fix_out, FIX_REASON, qty_out=1).event_ids[0]
    on_correction = client(other_supervisor).get(event_page(second))
    assert void_link(second) in links(on_correction)
    assert correct_link(second) not in links(on_correction)


def test_s8_a_voided_entry_has_no_buttons(supervisor: User, fix_out: int) -> None:
    void(supervisor, fix_out, VOID_REASON)

    response = client(supervisor).get(event_page(fix_out))

    assert not {void_link(fix_out), correct_link(fix_out)} & links(response)


def test_s8_an_entry_on_a_closed_batch_has_no_buttons(
    tech: User, supervisor: User, fix_batch: int, fix_out: int
) -> None:
    log_entry(
        uuid.uuid4(), tech, fix_batch, LogEntry("out", 9, reason_code="out_given_away")
    )
    close(uuid.uuid4(), tech, fix_batch)

    response = client(supervisor).get(event_page(fix_out))

    assert not {void_link(fix_out), correct_link(fix_out)} & links(response)


# ------------------------------------------------------------ who may open it
@pytest.mark.parametrize("person", NOT_WORKERS[1:])
def test_ac18_no_role_gets_the_403_page(
    person: str, fix_out: int, request: pytest.FixtureRequest
) -> None:
    assert (
        client(request.getfixturevalue(person)).get(event_page(fix_out)).status_code
        == 403
    )


@pytest.mark.parametrize("subpage", ["", "void", "correct"])  # not `page`: Playwright's
def test_s5_1_an_unknown_event_is_404(supervisor: User, subpage: str) -> None:
    assert client(supervisor).get(event_page(999999, subpage)).status_code == 404


def test_s5_1_the_event_page_takes_no_post(supervisor: User, fix_out: int) -> None:
    assert client(supervisor).post(event_page(fix_out), {}).status_code == 405


# --------------------------------------------------------------- the history
def test_s5_6_each_history_row_links_to_its_event_page(
    tech: User, fix_batch: int, fix_out: int
) -> None:
    response = client(tech).get(batch_page(fix_batch))

    assert event_page(fix_out) in links(response)


def test_s5_6_the_history_says_who_entered_it_only_when_it_differs(
    tech: User, supervisor: User, fix_batch: int, fix_out: int
) -> None:
    log_entry(
        uuid.uuid4(),
        supervisor,
        fix_batch,
        LogEntry("count", 8, staff_id=tech.pk),
    )

    shown = words(client(supervisor).get(batch_page(fix_batch)))

    assert "tech_1 (entered by supervisor_1)" in shown
    assert "tech_1 (entered by tech_1)" not in shown


@pytest.mark.parametrize("person", ["supervisor", "admin"])
def test_ac17_a_reviewer_sees_not_checked_on_unreviewed_rows(
    person: str, fix_batch: int, fix_out: int, request: pytest.FixtureRequest
) -> None:
    shown = words(client(request.getfixturevalue(person)).get(batch_page(fix_batch)))

    assert "Not checked" in shown


def test_ac17_not_on_reviewed_or_voided_rows(
    supervisor: User, tech: User, fix_batch: int, fix_out: int
) -> None:
    page = batch_page(fix_batch)
    intake = Event.objects.get(batch_id=fix_batch, action="intake")
    review(supervisor, intake.operation_id)
    review(supervisor, Event.objects.get(pk=fix_out).operation_id)
    assert "Not checked" not in words(client(supervisor).get(page))

    # A Tech's own Undo marks nothing reviewed: the voided original leaves the
    # queue and shows no mark; only its (unreviewed) Void row does.
    [extra] = log_entry(
        uuid.uuid4(), tech, fix_batch, LogEntry("out", 1, reason_code="out_given_away")
    ).event_ids
    void(tech, extra, VOID_REASON)

    shown = words(client(supervisor).get(page))
    assert "Out (voided)" in shown
    assert shown.count("Not checked") == 1


@pytest.mark.parametrize("person", ["tech", "read_only"])
def test_ac17_never_for_a_tech_or_read_only(
    person: str, fix_batch: int, fix_out: int, request: pytest.FixtureRequest
) -> None:
    shown = words(client(request.getfixturevalue(person)).get(batch_page(fix_batch)))

    assert "Not checked" not in shown


def test_ac20_the_history_costs_three_queries_for_a_supervisor_however_many_events(
    tech: User, supervisor: User, fix_batch: int, fix_out: int
) -> None:
    """The Not-checked mark is an `Exists` on the history query: no fourth."""
    reader = client(supervisor)
    with CaptureQueriesContext(connection) as few:
        reader.get(batch_page(fix_batch))

    for _ in range(8):  # the batch holds 9 after fix_out
        log_entry(
            uuid.uuid4(),
            tech,
            fix_batch,
            LogEntry("out", 1, reason_code="out_given_away"),
        )
    with CaptureQueriesContext(connection) as many:
        response = reader.get(batch_page(fix_batch))

    assert "Not checked" in words(response)  # the Supervisor's branch really ran
    assert len(many) == len(few)


def test_g4_correct_page_is_a_404_when_the_entry_is_no_longer_counted(
    supervisor: User, fix_out: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(Event.objects, "effective_events", lambda batch_id: [])

    response = client(supervisor).get(correct_link(fix_out))

    assert response.status_code == 404
