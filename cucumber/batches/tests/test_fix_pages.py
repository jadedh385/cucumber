"""U1.4b AC13, AC14, AC18, AC19, design §5.3, §5.4: the Void and Correct pages.

Each has a check step that saves nothing and says what will change (the real
write, rolled back), a save that lands on the batch page with the done words,
and refusals under their field. The original stays; a fix is a new row.

Red until G3: the pages don't exist yet. Contracts G2 fixed are in `fixes.py`.
"""

import uuid
from datetime import datetime, timedelta

import pytest
from django.contrib.auth.models import User

from cucumber.accounts.tests.helpers import redirect_target
from cucumber.batches.tests.conftest import started
from cucumber.batches.tests.fixes import (
    DATE_REASON,
    FIX_REASON,
    MINUS,
    VOID_REASON,
    aged,
    client,
    correct_form,
    event_page,
    said,
    void_form,
    written,
)
from cucumber.batches.tests.test_batch_pages import (
    HTMX,
    batch_page,
    field_names,
    words,
)
from cucumber.core.dates import BANGKOK, bangkok_today
from cucumber.core.tests.stock import days_ago, live_count
from cucumber.events.entries import LogEntry, log_entry
from cucumber.events.models import Event, EventReview
from cucumber.events.services import close, correct, split, void

pytestmark = pytest.mark.django_db


def out_entry(qty: int, **values: object) -> LogEntry:
    return LogEntry("out", qty, reason_code="out_given_away", **values)  # type: ignore[arg-type]


# ================================================================= Void (§5.3)
def test_s5_3_the_void_page_asks_for_its_fields_and_only_void_reasons(
    supervisor: User, fix_out: int
) -> None:
    response = client(supervisor).get(event_page(fix_out, "void"))

    assert field_names(response) == {"reason_code", "note", "operation_id", "step"}
    shown = words(response)
    assert "Wrong batch" in shown and "Duplicate entry" in shown
    assert "Wrong quantity" not in shown


def test_ac19_the_void_check_step_says_what_it_does_and_saves_nothing(
    supervisor: User, fix_out: int, fix_batch: int
) -> None:
    before = written()

    response = client(supervisor).post(
        event_page(fix_out, "void"), void_form(step="check")
    )

    assert response.status_code == 200
    shown = words(response)
    assert f"({MINUS}3 vessels) on PHL004 · B001?" in shown
    assert "It will hold 12 vessels (now 9)." in shown
    assert "Save" in shown and "Change" in shown
    assert written() == before
    assert live_count(fix_batch) == 9


def test_ac13_saving_a_void_keeps_the_original_and_lands_on_the_batch_page(
    supervisor: User, fix_out: int, fix_batch: int
) -> None:
    response = client(supervisor).post(
        event_page(fix_out, "void"), void_form(note="typo"), follow=True
    )

    assert response.redirect_chain[-1][0] == batch_page(fix_batch)
    assert "Entry voided. PHL004 · B001 holds 12 vessels." in words(response)
    assert Event.objects.filter(pk=fix_out).exists()
    [fix] = Event.objects.filter(voids_event_id=fix_out)
    assert (fix.reason_id, fix.note) == (VOID_REASON, "typo")
    assert live_count(fix_batch) == 12


def test_s5_1_an_htmx_save_is_a_204_with_hx_redirect(
    supervisor: User, fix_out: int, fix_batch: int
) -> None:
    response = client(supervisor).post(
        event_page(fix_out, "void"), void_form(), headers=HTMX
    )

    assert response.status_code == 204
    assert redirect_target(response)[0] == batch_page(fix_batch)


def test_g5_change_sends_the_form_alone_to_htmx(supervisor: User, fix_out: int) -> None:
    response = client(supervisor).post(
        event_page(fix_out, "void"), void_form(step="change"), headers=HTMX
    )

    assert response.status_code == 200
    assert response.content.decode().lstrip().startswith("<form")


def test_ac19_a_double_tap_saves_once(supervisor: User, fix_out: int) -> None:
    form = void_form()

    client(supervisor).post(event_page(fix_out, "void"), form)
    again = client(supervisor).post(event_page(fix_out, "void"), form, follow=True)

    assert Event.objects.filter(voids_event_id=fix_out).count() == 1
    assert again.status_code == 200


def test_ac19_a_resend_after_a_void_that_voided_a_batch_is_already_saved(
    tech: User, supervisor: User, fix_plant: int
) -> None:
    parent = started(tech, fix_plant)
    saved = split(uuid.uuid4(), tech, parent, 4, "for Kim")
    form = void_form()

    client(supervisor).post(event_page(saved.event_ids[0], "void"), form)
    again = client(supervisor).post(event_page(saved.event_ids[0], "void"), form)

    assert again.status_code in (200, 302)
    assert Event.objects.filter(action="void").count() == 2  # one per side


def test_ac13_no_reason_is_said(supervisor: User, fix_out: int) -> None:
    before = written()

    response = client(supervisor).post(
        event_page(fix_out, "void"), void_form(reason_code="")
    )

    assert "Choose a reason." in words(response)
    assert written() == before


def test_ac13_a_reason_from_another_list_is_refused(
    supervisor: User, fix_out: int
) -> None:
    response = client(supervisor).post(
        event_page(fix_out, "void"), void_form(reason_code=FIX_REASON)
    )

    assert "Choose another." in words(response)
    assert not Event.objects.filter(voids_event_id=fix_out).exists()


# -------------------------------------------------------- who may void (AC13)
def test_ac13_a_tech_voids_their_own_entry_within_ten_minutes(
    tech: User, fix_out: int, fix_batch: int
) -> None:
    client(tech).post(event_page(fix_out, "void"), void_form())

    assert live_count(fix_batch) == 12


def test_ac13_not_at_eleven_minutes(tech: User, fix_out: int, fix_batch: int) -> None:
    aged(fix_out)
    before = written()

    response = client(tech).post(event_page(fix_out, "void"), void_form())

    assert said(response, "undo_too_late")
    assert written() == before
    assert live_count(fix_batch) == 9


def test_ac13_a_tech_may_not_void_a_colleagues_entry(
    other_tech: User, fix_out: int
) -> None:
    response = client(other_tech).post(event_page(fix_out, "void"), void_form())

    assert said(response, "undo_not_yours")
    assert not Event.objects.filter(voids_event_id=fix_out).exists()


def test_ac13_a_supervisor_may_not_void_their_own_entry_after_ten_minutes(
    supervisor: User, fix_batch: int
) -> None:
    [event] = log_entry(uuid.uuid4(), supervisor, fix_batch, out_entry(1)).event_ids
    aged(event)

    response = client(supervisor).post(event_page(event, "void"), void_form())

    assert said(response, "fix_own_entry")


def test_ac13_the_admin_may_void_anything(
    admin: User, supervisor: User, fix_batch: int
) -> None:
    [event] = log_entry(uuid.uuid4(), supervisor, fix_batch, out_entry(1)).event_ids
    aged(event)

    client(admin).post(event_page(event, "void"), void_form())

    assert Event.objects.filter(voids_event_id=event).exists()


@pytest.mark.parametrize("person", ["read_only", "no_role"])
def test_ac18_read_only_and_no_role_get_the_403_page(
    person: str, fix_out: int, request: pytest.FixtureRequest
) -> None:
    who = client(request.getfixturevalue(person))
    before = written()

    assert who.get(event_page(fix_out, "void")).status_code == 403
    assert who.post(event_page(fix_out, "void"), void_form()).status_code == 403
    assert written() == before


# -------------------------------------------------- what a Void takes back (F3, F6)
def test_f3_a_splits_void_lists_both_sides_and_the_batch_voided_with_it(
    tech: User, supervisor: User, fix_plant: int
) -> None:
    parent = started(tech, fix_plant)
    saved = split(uuid.uuid4(), tech, parent, 5, "for Kim")

    response = client(supervisor).post(
        event_page(saved.event_ids[0], "void"), void_form(step="check")
    )

    shown = words(response)
    assert "This voids 2 entries" in shown
    assert f"the Split out of PHL004 · B001 ({MINUS}5)" in shown
    assert "is voided with it" in shown


def test_f6_voiding_a_close_says_the_batch_reopens(
    tech: User, supervisor: User, fix_batch: int, fix_out: int
) -> None:
    log_entry(uuid.uuid4(), tech, fix_batch, out_entry(9))
    [closing] = close(uuid.uuid4(), tech, fix_batch).event_ids

    response = client(supervisor).post(
        event_page(closing, "void"), void_form(step="check")
    )

    assert "PHL004 · B001 reopens at 0." in words(response)


def test_u1_4a_f6_a_sale_says_to_void_and_log_it_again(
    tech: User, supervisor: User, fix_batch: int
) -> None:
    sale = LogEntry("sale", 2, sale_channel="shopify", order_id="SO-1042")
    [event] = log_entry(uuid.uuid4(), tech, fix_batch, sale).event_ids

    response = client(supervisor).post(
        event_page(event, "void"), void_form(step="check")
    )

    assert "To fix the channel or order ID, void this Sale and log it again." in words(
        response
    )


# ----------------------------------------------- refused, naming the entry (AC14)
def below_zero(tech: User, plant: int) -> tuple[int, int, int]:
    """10, a Count of 20, then an Out of 15: voiding the Count breaks the Out."""
    batch = started(tech, plant, qty=10, occurred_at=days_ago(3, 9))
    [counted] = log_entry(
        uuid.uuid4(), tech, batch, LogEntry("count", 20, occurred_at=days_ago(2, 9))
    ).event_ids
    [out] = log_entry(
        uuid.uuid4(), tech, batch, out_entry(15, occurred_at=days_ago(1, 9))
    ).event_ids
    return batch, counted, out


def test_ac14_a_void_that_leaves_a_later_out_short_names_it_and_saves_nothing(
    tech: User, supervisor: User, fix_plant: int
) -> None:
    batch, counted, _ = below_zero(tech, fix_plant)
    before = written()

    response = client(supervisor).post(event_page(counted, "void"), void_form())

    shown = words(response)
    assert said(response, "batch_count_not_negative")
    assert "First: Out of" in shown
    assert written() == before
    assert live_count(batch) == 5


def test_ac14_the_check_step_refuses_the_same_way_with_422_for_htmx(
    tech: User, supervisor: User, fix_plant: int
) -> None:
    _, counted, _ = below_zero(tech, fix_plant)

    response = client(supervisor).post(
        event_page(counted, "void"), void_form(step="check"), headers=HTMX
    )

    assert response.status_code == 422
    assert "First: Out of" in words(response)


def test_ac14_voiding_an_intake_under_later_entries_lists_them(
    tech: User, supervisor: User, fix_batch: int, fix_out: int
) -> None:
    intake = Event.objects.get(batch_id=fix_batch, action="intake").pk

    response = client(supervisor).post(event_page(intake, "void"), void_form())

    assert said(response, "void_has_later_events")
    assert "Out" in words(response)
    assert live_count(fix_batch) == 9


# ============================================================== Correct (§5.4)
def test_s5_4_the_correct_page_asks_for_its_fields_and_no_reason(
    supervisor: User, fix_out: int
) -> None:
    response = client(supervisor).get(event_page(fix_out, "correct"))

    assert field_names(response) == {"qty", "date", "note", "operation_id", "step"}


def test_s5_4_the_quantity_is_filled_with_the_entrys_value(
    supervisor: User, fix_out: int
) -> None:
    page = client(supervisor).get(event_page(fix_out, "correct")).content.decode()

    assert 'name="qty"' in page and 'value="3"' in page


def test_f5_a_starts_own_intake_with_a_stage_offers_the_stage(
    supervisor: User, fix_batch: int
) -> None:
    intake = Event.objects.get(batch_id=fix_batch, action="intake").pk

    fields = field_names(client(supervisor).get(event_page(intake, "correct")))

    assert "stage" in fields


def test_f5_an_intake_made_by_a_split_has_no_stage(
    tech: User, supervisor: User, fix_plant: int
) -> None:
    saved = split(uuid.uuid4(), tech, started(tech, fix_plant), 5, "for Kim")
    child_intake = next(
        e for e in saved.event_ids if Event.objects.get(pk=e).action == "intake"
    )

    fields = field_names(client(supervisor).get(event_page(child_intake, "correct")))

    assert "stage" not in fields
    assert {"qty", "date"} <= fields


def test_ac19_the_correct_check_step_says_what_changes_and_saves_nothing(
    supervisor: User, fix_out: int, fix_batch: int
) -> None:
    before = written()

    response = client(supervisor).post(
        event_page(fix_out, "correct"), correct_form(2, step="check")
    )

    shown = words(response)
    assert f"on PHL004 · B001: 3 {chr(8594)} 2 vessels." in shown
    assert "It will hold 10 vessels (now 9)." in shown
    assert written() == before
    assert live_count(fix_batch) == 9


def test_ac13_saving_a_correction_keeps_the_original_and_lands_on_the_batch_page(
    supervisor: User, fix_out: int, fix_batch: int
) -> None:
    response = client(supervisor).post(
        event_page(fix_out, "correct"), correct_form(2), follow=True
    )

    assert response.redirect_chain[-1][0] == batch_page(fix_batch)
    assert "Entry corrected. PHL004 · B001 holds 10 vessels." in words(response)
    [fix] = Event.objects.filter(corrects_event_id=fix_out)
    assert (fix.qty_out, fix.reason_id) == (2, FIX_REASON)
    assert Event.objects.get(pk=fix_out).qty_out == 3


def test_the_reason_is_picked_from_what_changed(
    other_supervisor: User, old_out: tuple[int, int]
) -> None:
    _, out = old_out

    def day(back: int) -> str:
        return days_ago(back, 0).date().isoformat()

    sent = client(other_supervisor)

    sent.post(event_page(out, "correct"), correct_form(3, date=day(14)))  # date
    sent.post(event_page(out, "correct"), correct_form(2, date=day(13)))  # both
    sent.post(event_page(out, "correct"), correct_form(1, date=day(13)))  # quantity

    reasons = Event.objects.filter(corrects_event_id=out).order_by("id")
    assert [fix.reason_id for fix in reasons][-3:] == [
        "correction_wrong_date",
        "correction_other",
        "correction_wrong_quantity",
    ]


def test_f10_nothing_changed_is_said_and_nothing_is_written(
    supervisor: User, fix_out: int
) -> None:
    before = written()

    response = client(supervisor).post(event_page(fix_out, "correct"), correct_form(3))

    assert said(response, "correction_no_change")
    assert written() == before


def test_f10_a_double_tap_on_a_correction_saves_once(
    supervisor: User, fix_out: int
) -> None:
    form = correct_form(2)

    client(supervisor).post(event_page(fix_out, "correct"), form)
    again = client(supervisor).post(event_page(fix_out, "correct"), form, follow=True)

    assert Event.objects.filter(corrects_event_id=fix_out).count() == 1
    assert "Change at least one value." not in words(again)


def test_ac13_a_bad_quantity_is_said(supervisor: User, fix_out: int) -> None:
    for qty in ["", "0", "-1", "1.5", "many"]:
        response = client(supervisor).post(
            event_page(fix_out, "correct"), correct_form(qty)
        )
        assert response.status_code == 200 and "Correct" in words(response), qty
    assert not Event.objects.filter(corrects_event_id=fix_out).exists()


# ------------------------------------------------ the date (F8) and old entries
@pytest.fixture
def old_out(tech: User, supervisor: User, fix_plant: int) -> tuple[int, int]:
    """An Out dated 15 days ago on a batch started 21 days ago: (batch, event).

    Made through the services: a reviewer's date fix may go back past 7 days.
    """
    batch = started(tech, fix_plant)
    [intake] = Event.objects.filter(batch_id=batch).values_list("pk", flat=True)
    correct(supervisor, intake, DATE_REASON, occurred_at=days_ago(21, 9))
    [out] = log_entry(
        uuid.uuid4(), tech, batch, out_entry(3, occurred_at=days_ago(6, 0))
    ).event_ids
    correct(supervisor, out, DATE_REASON, occurred_at=days_ago(15, 0))
    return batch, out


def effective_date(batch: int, event: int) -> datetime:
    [found] = [e for e in Event.objects.effective_events(batch) if e.id == event]
    return found.occurred_at.astimezone(BANGKOK)


def test_f8_an_entry_older_than_seven_days_takes_a_quantity_fix(
    other_supervisor: User, old_out: tuple[int, int]
) -> None:
    batch, out = old_out

    page = client(other_supervisor).get(event_page(out, "correct"))
    assert page.status_code == 200

    client(other_supervisor).post(event_page(out, "correct"), correct_form(2))

    assert live_count(batch) == 10


def test_f8_and_a_date_fix_to_another_old_day_keeping_the_time_of_day(
    other_supervisor: User, old_out: tuple[int, int]
) -> None:
    batch, out = old_out
    new_day = days_ago(14, 0).date().isoformat()

    client(other_supervisor).post(
        event_page(out, "correct"), correct_form(3, date=new_day)
    )

    moved = effective_date(batch, out)
    assert (moved.date().isoformat(), moved.hour) == (new_day, 0)


def test_f8_a_date_fix_to_today_is_not_dropped_and_keeps_the_time_of_day(
    other_supervisor: User, old_out: tuple[int, int]
) -> None:
    batch, out = old_out

    client(other_supervisor).post(
        event_page(out, "correct"),
        correct_form(3, date=bangkok_today().isoformat()),
    )

    moved = effective_date(batch, out)
    assert (moved.date(), moved.hour) == (bangkok_today(), 0)


def test_f8_tomorrow_is_refused(supervisor: User, fix_out: int) -> None:
    tomorrow = (bangkok_today() + timedelta(days=1)).isoformat()
    before = written()

    response = client(supervisor).post(
        event_page(fix_out, "correct"), correct_form(2, date=tomorrow)
    )

    assert "The date can't be in the future." in words(response)
    assert written() == before


# --------------------------------------------------------- Splits, Close, Sale
def test_f4_a_splits_correct_page_has_quantity_and_date_and_changes_both_sides(
    tech: User, supervisor: User, fix_plant: int
) -> None:
    parent = started(tech, fix_plant, occurred_at=days_ago(6, 9))
    saved = split(uuid.uuid4(), tech, parent, 5, "for Kim")
    [child] = saved.batch_ids
    out = next(e for e in saved.event_ids if Event.objects.get(pk=e).action == "split")
    assert {"qty", "date"} <= field_names(
        client(supervisor).get(event_page(out, "correct"))
    )
    new_day = days_ago(3, 10).date().isoformat()

    client(supervisor).post(event_page(out, "correct"), correct_form(4, date=new_day))

    assert (live_count(parent), live_count(child)) == (8, 4)
    for event in saved.event_ids:
        assert (
            effective_date(Event.objects.get(pk=event).batch_id, event)
            .date()
            .isoformat()
            == new_day
        )


def test_f4_a_close_has_no_correct_page(
    tech: User, supervisor: User, fix_batch: int, fix_out: int
) -> None:
    log_entry(uuid.uuid4(), tech, fix_batch, out_entry(9))
    [closing] = close(uuid.uuid4(), tech, fix_batch).event_ids

    assert client(supervisor).get(event_page(closing, "correct")).status_code == 404


def test_f11_a_void_row_has_no_void_or_correct_page(
    supervisor: User, other_supervisor: User, fix_out: int
) -> None:
    [voiding] = void(supervisor, fix_out, VOID_REASON).event_ids

    for page in ["void", "correct"]:
        assert (
            client(other_supervisor).get(event_page(voiding, page)).status_code == 404
        )


def test_u1_4a_f6_a_sales_correct_page_says_to_void_and_log_it_again(
    tech: User, supervisor: User, fix_batch: int
) -> None:
    sale = LogEntry("sale", 2, sale_channel="shopify", order_id="SO-1042")
    [event] = log_entry(uuid.uuid4(), tech, fix_batch, sale).event_ids

    response = client(supervisor).get(event_page(event, "correct"))

    assert "To fix the channel or order ID, void this Sale and log it again." in words(
        response
    )


# -------------------------------------------------------- who may correct (AC13)
def test_ac13_a_supervisor_may_not_correct_their_own_entry(
    supervisor: User, fix_batch: int
) -> None:
    [event] = log_entry(uuid.uuid4(), supervisor, fix_batch, out_entry(3)).event_ids

    response = client(supervisor).post(event_page(event, "correct"), correct_form(2))

    assert said(response, "fix_own_entry")


def test_ac13_the_admin_may_correct_a_supervisors_entry(
    admin: User, supervisor: User, fix_batch: int
) -> None:
    [event] = log_entry(uuid.uuid4(), supervisor, fix_batch, out_entry(3)).event_ids

    client(admin).post(event_page(event, "correct"), correct_form(2))

    assert Event.objects.filter(corrects_event_id=event).exists()


@pytest.mark.parametrize("person", ["tech", "read_only", "no_role"])
def test_ac18_only_reviewers_open_the_correct_page(
    person: str, fix_out: int, request: pytest.FixtureRequest
) -> None:
    who = client(request.getfixturevalue(person))
    before = written()

    assert who.get(event_page(fix_out, "correct")).status_code == 403
    assert who.post(event_page(fix_out, "correct"), correct_form(2)).status_code == 403
    assert written() == before


def test_ac14_a_correction_that_leaves_a_later_out_short_names_it(
    tech: User, supervisor: User, fix_plant: int
) -> None:
    batch, counted, _ = below_zero(tech, fix_plant)

    response = client(supervisor).post(event_page(counted, "correct"), correct_form(12))

    assert said(response, "batch_count_not_negative")
    assert "First: Out of" in words(response)
    assert live_count(batch) == 5


# ---------------------------------------------------------------- AC15 reviews
def reviewers_of(event: int) -> list[int]:
    return list(
        EventReview.objects.filter(event_id=event).values_list("reviewer_id", flat=True)
    )


def test_ac15_a_supervisors_void_marks_the_techs_entry_reviewed(
    supervisor: User, fix_out: int
) -> None:
    client(supervisor).post(event_page(fix_out, "void"), void_form())

    assert reviewers_of(fix_out) == [supervisor.pk]


def test_ac15_a_supervisors_correction_marks_the_techs_entry_reviewed(
    supervisor: User, fix_out: int
) -> None:
    client(supervisor).post(event_page(fix_out, "correct"), correct_form(2))

    assert reviewers_of(fix_out) == [supervisor.pk]


def test_ac15_a_techs_undo_through_the_page_leaves_no_review(
    tech: User, fix_out: int
) -> None:
    response = client(tech).post(event_page(fix_out, "void"), void_form())

    assert Event.objects.filter(voids_event_id=fix_out).exists(), response.status_code
    assert reviewers_of(fix_out) == []
