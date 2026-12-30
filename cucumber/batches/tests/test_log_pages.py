"""U1.4a AC1–AC9, AC11, AC18–AC20, design §5: the five log pages and the
batch page's fuller history.

Count, Contamination, Out, Sale and Loss are one view behind two rows
(`LOG_WORK` for four, `SPLIT_CLOSE_LOSS` for Loss). Each has a check step
that saves nothing and says what will be saved, worked out at the entry's own
date; Save lands on the batch page with the done words. A refusal is 200 with
the page or 422 with the form, under its field; a role not allowed gets the
403 page. The history gains Week and Detail.

Contracts G2 fixed (where §5 left them open): the fields are `qty`, `date`,
`note`, `operation_id` and `step` (`check`, `save`, `change`) on every page,
plus `reason_code` (Contamination, Out, Loss) or `sale_channel` and
`order_id` (Sale); the pages are `/batches/<id>/<action>/`; a page says
"Holds N <unit>"; the history's week comes from `pages.week_of`.

Red until G3: none of these pages exists yet, and `week_of` is a stub.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext

from cucumber.accounts.tests.helpers import Response, redirect_target, text
from cucumber.batches.pages import week_of
from cucumber.batches.tests.conftest import NOT_WORKERS, VOID_REASON, WORKERS, started
from cucumber.batches.tests.conftest import written as rows_written
from cucumber.batches.tests.test_batch_pages import (
    HTMX,
    batch_page,
    client_of,
    field_names,
    links,
    words,
)
from cucumber.core.dates import bangkok_today, week_words
from cucumber.core.refusals import MESSAGES
from cucumber.core.tests.stock import days_ago, intake_into_new_batch, live_count
from cucumber.events.entries import LogEntry, log_entry
from cucumber.events.models import Event
from cucumber.events.services import close, void
from cucumber.plants.tests.conftest import plant_in

pytestmark = pytest.mark.django_db

ACTIONS = ["count", "contamination", "out", "sale", "loss"]
TAKING_OUT = ["contamination", "out", "sale", "loss"]
BASE_FIELDS = {"qty", "date", "note", "operation_id", "step"}
FIELDS = {
    "count": BASE_FIELDS,
    "contamination": BASE_FIELDS | {"reason_code"},
    "out": BASE_FIELDS | {"reason_code"},
    "loss": BASE_FIELDS | {"reason_code"},
    "sale": BASE_FIELDS | {"sale_channel", "order_id"},
}
NEEDS = {
    "count": {},
    "contamination": {"reason_code": "contamination_fungal"},
    "out": {"reason_code": "out_given_away"},
    "loss": {"reason_code": "loss_rot"},
    "sale": {"sale_channel": "shopify", "order_id": "SO-1042"},
}
LABELS = {"count": "Count", "contamination": "Contamination", "out": "Out"}
LABELS |= {"sale": "Sale", "loss": "Loss"}


# ------------------------------------------------------------------ helpers
def log_form(action: str, qty: object, **overrides: object) -> dict[str, object]:
    """A valid post for `action`'s page, dated today, saving."""
    return {
        "operation_id": str(uuid.uuid4()),
        "step": "save",
        "qty": str(qty),
        "date": bangkok_today().isoformat(),
        "note": "",
        **NEEDS[action],
        **overrides,
    }


def history(response: Response) -> str:
    shown = words(response)
    return shown[shown.index("History") :]


def logged(by: User, batch: int, action: str, qty: int, **values: object) -> int:
    entry = LogEntry(action, qty, **{**NEEDS[action], **values})  # type: ignore[arg-type]
    [event] = log_entry(uuid.uuid4(), by, batch, entry).event_ids
    return event


@pytest.fixture
def held(user: int) -> int:
    """A Portfolio plant, PHL004, so its batches read `PHL004 · Bnnn`."""
    return plant_in("portfolio", user, sku="PHL004")


@pytest.fixture
def tech_client(tech: User) -> Client:
    return client_of(tech)


@pytest.fixture
def batch(tech: User, held: int) -> int:
    """PHL004 · B001: 12 vessels in Magenta boxes, Lab at P2."""
    return started(tech, held)


# ------------------------------------------------------- the pages (§5.1, §5.2)
@pytest.mark.parametrize("action", ACTIONS)
def test_s5_1_each_log_page_asks_for_its_fields(
    tech_client: Client, batch: int, action: str
) -> None:
    response = tech_client.get(batch_page(batch, action))

    assert response.status_code == 200
    assert "no-store" in response["Cache-Control"]
    assert field_names(response) == FIELDS[action]
    shown = words(response)
    assert LABELS[action] in shown
    assert "PHL004 · B001" in shown
    assert "Holds 12 vessels" in shown


def test_s5_2_the_reason_list_holds_only_its_own_active_reasons(
    tech_client: Client, batch: int
) -> None:
    page = text(tech_client.get(batch_page(batch, "contamination")))

    assert 'value="contamination_fungal"' in page
    assert 'value="out_given_away"' not in page
    assert 'value="loss_rot"' not in page


def test_s5_2_the_sale_page_offers_the_channels(
    tech_client: Client, batch: int
) -> None:
    page = text(tech_client.get(batch_page(batch, "sale")))

    for channel in ["shopify", "line", "walk_in", "other"]:
        assert f'value="{channel}"' in page


def test_q3_the_contamination_page_offers_all_units(
    tech_client: Client, batch: int
) -> None:
    """Q3 a: whole-batch contamination is the number the batch holds; the
    "All 12" link only fills the field."""
    assert "All 12" in words(tech_client.get(batch_page(batch, "contamination")))


# -------------------------------------------------- the check step (AC19, §5.3)
@pytest.mark.parametrize(
    ("action", "qty", "said"),
    [
        ("count", 8, "PHL004 · B001 will be counted at 8 vessels (was 12, 4 fewer)."),
        (
            "contamination",
            3,
            "3 vessels will be taken out of PHL004 · B001 (Fungal)."
            " It will hold 9 vessels.",
        ),
        (
            "out",
            3,
            "3 vessels will be taken out of PHL004 · B001 (Given away)."
            " It will hold 9 vessels.",
        ),
        (
            "loss",
            3,
            "3 vessels will be taken out of PHL004 · B001 (Rot)."
            " It will hold 9 vessels.",
        ),
        (
            "sale",
            3,
            "3 vessels will be sold from PHL004 · B001 (Shopify, order SO-1042)."
            " It will hold 9 vessels.",
        ),
    ],
)
def test_ac19_the_check_step_says_what_will_be_saved_and_saves_nothing(
    tech_client: Client, batch: int, action: str, qty: int, said: str
) -> None:
    before = rows_written()

    response = tech_client.post(
        batch_page(batch, action), log_form(action, qty, step="check")
    )

    assert response.status_code == 200
    shown = words(response)
    assert said in shown
    assert "Save" in shown and "Change" in shown
    assert rows_written() == before


def test_s5_3_a_backdated_check_says_the_later_count_still_sets_it(
    tech: User, tech_client: Client, held: int
) -> None:
    """Review 6: the words come from the totals at the entry's own date."""
    batch = intake_into_new_batch(tech, held, 10, occurred_at=days_ago(3, 9))
    logged(tech, batch, "count", 2, occurred_at=days_ago(1, 9))
    two_days_ago = days_ago(2, 9).date().isoformat()

    response = tech_client.post(
        batch_page(batch, "out"), log_form("out", 5, step="check", date=two_days_ago)
    )

    shown = words(response)
    assert "5 plants will be taken out of PHL004 · B001 (Given away)." in shown
    assert "still sets it to 2" in shown


def test_g5_change_on_the_check_step_sends_the_form_alone_to_htmx(
    tech_client: Client, batch: int
) -> None:
    form = log_form("out", 3, step="change")

    htmx = tech_client.post(batch_page(batch, "out"), form, headers=HTMX)

    assert htmx.status_code == 200
    assert text(htmx).lstrip().startswith("<form")
    assert "<html" not in text(htmx)


# --------------------------------------------------------------- saving (§5.3)
@pytest.mark.parametrize("action", TAKING_OUT)
def test_s5_3_saving_lands_on_the_batch_page(
    tech_client: Client, batch: int, action: str
) -> None:
    response = tech_client.post(
        batch_page(batch, action), log_form(action, 3), follow=True
    )

    assert response.redirect_chain[-1][0] == batch_page(batch)
    assert live_count(batch) == 9


@pytest.mark.parametrize(
    ("action", "qty", "said"),
    [
        ("count", 8, "PHL004 · B001 counted at 8 vessels."),
        (
            "contamination",
            3,
            "3 vessels taken out of PHL004 · B001. It holds 9 vessels.",
        ),
        ("out", 3, "3 vessels taken out of PHL004 · B001. It holds 9 vessels."),
        ("loss", 3, "3 vessels taken out of PHL004 · B001. It holds 9 vessels."),
        ("sale", 3, "3 vessels sold from PHL004 · B001. It holds 9 vessels."),
    ],
)
def test_s5_3_the_done_words_say_what_was_saved(
    tech_client: Client, batch: int, action: str, qty: int, said: str
) -> None:
    response = tech_client.post(
        batch_page(batch, action), log_form(action, qty), follow=True
    )

    assert said in words(response)


def test_s5_3_a_backdated_count_says_what_was_entered(
    tech: User, tech_client: Client, held: int
) -> None:
    """G4 M1: a later Count already sets 2, so the batch holds 2, not the 8 saved.

    The batch starts before the backdated Count (U1.7 F15: `count_before_start`).
    """
    batch = started(tech, held, occurred_at=days_ago(3, 9))
    tech_client.post(batch_page(batch, "count"), log_form("count", 2))
    back = (bangkok_today() - timedelta(days=2)).isoformat()

    response = tech_client.post(
        batch_page(batch, "count"), log_form("count", 8, date=back), follow=True
    )

    assert "PHL004 · B001 counted at 8 vessels." in words(response)
    assert live_count(batch) == 2


def test_ac1_a_count_saved_from_its_page_sets_the_count(
    tech_client: Client, batch: int
) -> None:
    tech_client.post(batch_page(batch, "count"), log_form("count", 8))

    assert live_count(batch) == 8


def test_s5_3_an_htmx_save_is_a_204_with_hx_redirect(
    tech_client: Client, batch: int
) -> None:
    response = tech_client.post(
        batch_page(batch, "sale"), log_form("sale", 3), headers=HTMX
    )

    assert response.status_code == 204
    assert redirect_target(response)[0] == batch_page(batch)


# --------------------------------------------------------- double tap (AC6)
def test_ac6_a_double_tap_on_save_logs_once(tech_client: Client, batch: int) -> None:
    form = log_form("out", 3)

    tech_client.post(batch_page(batch, "out"), form)
    again = tech_client.post(batch_page(batch, "out"), form, follow=True)

    assert Event.objects.filter(batch_id=batch, action="out").count() == 1
    assert again.redirect_chain[-1][0] == batch_page(batch)


def test_ac6_a_double_tap_after_taking_every_unit_is_not_only_0_left(
    tech_client: Client, batch: int
) -> None:
    """Review 7: the save step never pre-checks, so the resend is "Already saved"."""
    form = log_form("out", 12)

    tech_client.post(batch_page(batch, "out"), form)
    again = tech_client.post(batch_page(batch, "out"), form, follow=True)

    assert again.redirect_chain[-1][0] == batch_page(batch)
    assert "Only 0" not in words(again)
    assert live_count(batch) == 0


# -------------------------------------------------- refusals under their field
@pytest.mark.parametrize(("headers", "status"), [({}, 200), (HTMX, 422)])
@pytest.mark.parametrize("action", TAKING_OUT)
def test_ac2_too_many_is_only_n_left_with_the_unit(
    tech_client: Client,
    batch: int,
    action: str,
    headers: dict[str, str],
    status: int,
) -> None:
    before = rows_written()

    response = tech_client.post(
        batch_page(batch, action), log_form(action, 13), headers=headers
    )

    assert response.status_code == status
    assert "Only 12 vessels left." in words(response)
    assert rows_written() == before


@pytest.mark.parametrize("action", ["contamination", "out", "loss"])
def test_ac3_no_reason_is_said(tech_client: Client, batch: int, action: str) -> None:
    response = tech_client.post(
        batch_page(batch, action), log_form(action, 1, reason_code="")
    )

    assert "Choose a reason." in words(response)
    assert live_count(batch) == 12


def test_ac3_a_reason_from_another_list_posted_directly_is_refused(
    tech_client: Client, batch: int
) -> None:
    response = tech_client.post(
        batch_page(batch, "out"), log_form("out", 1, reason_code="loss_rot")
    )

    assert response.status_code == 200
    assert "reason_code" in field_names(response)  # the form again, not done
    assert MESSAGES["reason_wrong_list"] in words(response)
    assert live_count(batch) == 12


def test_ac8_no_channel_is_said(tech_client: Client, batch: int) -> None:
    response = tech_client.post(
        batch_page(batch, "sale"), log_form("sale", 1, sale_channel="")
    )

    assert "Choose a channel." in words(response)
    assert live_count(batch) == 12


@pytest.mark.parametrize("order_id", ["", "x" * 61])
def test_ac8_a_bad_order_id_is_said(
    tech_client: Client, batch: int, order_id: str
) -> None:
    response = tech_client.post(
        batch_page(batch, "sale"), log_form("sale", 1, order_id=order_id)
    )

    assert "Order ID: 1 to 60 characters, no space at either end." in words(response)
    assert live_count(batch) == 12


@pytest.mark.parametrize("qty", ["0", "-1", "two", ""])
def test_s6_a_bad_quantity_is_said(tech_client: Client, batch: int, qty: str) -> None:
    response = tech_client.post(batch_page(batch, "out"), log_form("out", qty))

    assert response.status_code == 200
    assert "Enter a whole number, 1 or more." in words(response)
    assert live_count(batch) == 12


def test_s6_a_negative_count_is_said(tech_client: Client, batch: int) -> None:
    response = tech_client.post(batch_page(batch, "count"), log_form("count", "-1"))

    assert "Enter a whole number, 0 or more." in words(response)


def test_ac4_eight_days_back_is_said(tech_client: Client, batch: int) -> None:
    eight = days_ago(8, 9).date().isoformat()

    response = tech_client.post(
        batch_page(batch, "count"), log_form("count", 8, date=eight)
    )

    assert response.status_code == 200
    assert MESSAGES["event_within_7_days"] in words(response)
    assert live_count(batch) == 12
    assert Event.objects.filter(batch_id=batch, action="count").count() == 0


def test_ac5_a_closed_batch_s_log_page_says_it_is_not_open(
    tech: User, tech_client: Client, batch: int
) -> None:
    logged(tech, batch, "out", 12)
    close(uuid.uuid4(), tech, batch)

    response = tech_client.get(batch_page(batch, "count"))

    assert MESSAGES["batch_not_open"] in words(response)
    assert "qty" not in field_names(response)  # no form to fill


# --------------------------------------------------------- units (AC7)
@pytest.mark.parametrize(
    ("unit", "start", "holds", "too_many"),
    [
        ({"count_unit": "plant", "plants_per_vessel": None}, 10, "10 plants", 11),
        ({"count_unit": "vessel"}, 1, "1 vessel", 2),
        (
            {
                "count_unit": "mg",
                "plants_per_vessel": None,
                "location_code": "nursery",
                "stage_code": "S0",
            },
            250,
            "250 mg",
            251,
        ),
        (
            {
                "count_unit": "seed",
                "plants_per_vessel": None,
                "location_code": "nursery",
                "stage_code": "S0",
            },
            400,
            "400 seeds",
            401,
        ),
    ],  # fmt: skip
    ids=["plant", "one-vessel", "mg", "seed"],
)
def test_ac7_every_number_says_its_unit(
    tech: User,
    tech_client: Client,
    held: int,
    unit: dict[str, object],
    start: int,
    holds: str,
    too_many: int,
) -> None:
    batch = started(tech, held, qty=start, **unit)

    page = words(tech_client.get(batch_page(batch, "out")))
    refused = words(
        tech_client.post(batch_page(batch, "out"), log_form("out", too_many))
    )

    assert f"Holds {holds}" in page
    assert f"Only {holds} left." in refused


# --------------------------------------------- the batch page (AC18, AC19, §5.4)
def test_ac19_an_open_batch_offers_the_five_log_pages(
    tech_client: Client, batch: int
) -> None:
    found = links(tech_client.get(batch_page(batch)))

    for action in ACTIONS:
        assert batch_page(batch, action) in found, action


def test_ac18_read_only_sees_no_log_buttons(read_only: User, batch: int) -> None:
    found = links(client_of(read_only).get(batch_page(batch)))

    for action in ACTIONS:
        assert batch_page(batch, action) not in found, action


def test_ac5_a_closed_batch_offers_no_log_buttons(
    tech: User, tech_client: Client, batch: int
) -> None:
    logged(tech, batch, "out", 12)
    close(uuid.uuid4(), tech, batch)

    found = links(tech_client.get(batch_page(batch)))

    for action in ACTIONS:
        assert batch_page(batch, action) not in found, action


def test_s5_4_the_history_has_week_and_detail_columns(
    tech: User, tech_client: Client, batch: int
) -> None:
    logged(tech, batch, "out", 1)

    shown = history(tech_client.get(batch_page(batch)))

    for column in ["When", "Week", "Action", "Quantity", "Detail", "Who"]:
        assert column in shown, column


def test_ac9_a_sale_reads_sold_with_its_channel_and_order(
    tech: User, tech_client: Client, batch: int
) -> None:
    logged(tech, batch, "sale", 3)

    assert "Sold: 3 vessels, Shopify, SO-1042" in history(
        tech_client.get(batch_page(batch))
    )


def test_ac3_the_detail_shows_the_reason_and_the_note(
    tech: User, tech_client: Client, batch: int
) -> None:
    logged(tech, batch, "loss", 2, note="dropped the tray")

    shown = history(tech_client.get(batch_page(batch)))

    assert "Rot" in shown
    assert "dropped the tray" in shown
    assert "2 vessels" in shown


@pytest.mark.parametrize(
    ("counted", "said"),
    [
        (8, "4 fewer"),
        (11, "1 fewer"),
        (12, "no change"),
        (13, "1 more"),
        (15, "3 more"),
    ],
)
def test_ac1_a_count_shows_its_difference(
    tech: User, tech_client: Client, batch: int, counted: int, said: str
) -> None:
    logged(tech, batch, "count", counted)

    shown = history(tech_client.get(batch_page(batch)))

    assert f"= {counted} vessels" in shown
    assert said in shown


def test_s5_4_a_voided_count_shows_no_difference(
    tech: User, tech_client: Client, batch: int
) -> None:
    count = logged(tech, batch, "count", 8)
    void(tech, count, VOID_REASON)

    shown = history(tech_client.get(batch_page(batch)))

    assert "4 fewer" not in shown
    assert "Void" in shown


def test_ac11_the_history_shows_this_week(
    tech: User, tech_client: Client, batch: int
) -> None:
    logged(tech, batch, "out", 1)

    assert week_words(bangkok_today()) in history(tech_client.get(batch_page(batch)))


def test_ac11_a_monday_morning_in_bangkok_is_that_mondays_week(
    tech: User, tech_client: Client, held: int
) -> None:
    """03:00 Monday in Bangkok is still Sunday in UTC. A history that took the
    UTC date would show the week before."""
    back = bangkok_today().weekday() or 7  # the latest Monday, 1 to 7 days back
    monday = days_ago(back, 3)
    # Started before the Count (U1.7 F15: `count_before_start`).
    batch = started(tech, held, occurred_at=days_ago(back, 1))
    logged(tech, batch, "count", 12, occurred_at=monday)

    shown = history(tech_client.get(batch_page(batch)))

    assert monday.weekday() == 0
    assert week_words(monday.date()) in shown
    assert week_words(monday.date() - timedelta(days=1)) not in shown


def test_ac20_the_history_costs_the_same_queries_however_many_events(
    tech: User, tech_client: Client, batch: int
) -> None:
    logged(tech, batch, "out", 1)
    logged(tech, batch, "count", 11)
    with CaptureQueriesContext(connection) as few:
        tech_client.get(batch_page(batch))

    for n in range(4):
        logged(tech, batch, "sale", 1, order_id=f"SO-{n}")  # one each (U5.7 F2)
        logged(tech, batch, "contamination", 1)
        logged(tech, batch, "count", live_count(batch))
    with CaptureQueriesContext(connection) as many:
        tech_client.get(batch_page(batch))

    assert len(many) == len(few)


# --------------------------------------------------------------- week (AC11)
@pytest.mark.parametrize(
    ("moment", "week"),
    [
        # Sunday 23:59 and Monday 00:01 in Bangkok (UTC+7).
        (datetime(2026, 11, 15, 16, 59, tzinfo=UTC), "26 NOV Week 2"),
        (datetime(2026, 11, 15, 17, 1, tzinfo=UTC), "26 NOV Week 3"),
        # 2027-01-01 03:00 in Bangkok is still in 2026's 53rd week.
        (datetime(2026, 12, 31, 20, 0, tzinfo=UTC), "26 DEC Week 5"),
        # 2025-12-29 is a Monday in 2026's first week.
        (datetime(2025, 12, 29, 1, 0, tzinfo=UTC), "26 JAN Week 1"),
        # 2025-12-28 23:30 in Bangkok, a Sunday: still 2025.
        (datetime(2025, 12, 28, 16, 30, tzinfo=UTC), "25 DEC Week 4"),
    ],
)
def test_ac11_the_week_is_iso_on_the_bangkok_date(moment: datetime, week: str) -> None:
    assert week_of(moment) == week


# ----------------------------------------------------------- who (AC18)
@pytest.mark.parametrize("method", ["get", "post"])
@pytest.mark.parametrize("person", NOT_WORKERS)
def test_ac18_read_only_and_no_role_get_the_403_page_and_nothing_changes(
    batch: int, person: str, method: str, request: pytest.FixtureRequest
) -> None:
    client = client_of(request.getfixturevalue(person))
    before = rows_written()

    for action in ACTIONS:
        data = log_form(action, 1) if method == "post" else {}
        response = getattr(client, method)(batch_page(batch, action), data)
        assert response.status_code == 403, action

    assert rows_written() == before


@pytest.mark.parametrize("person", WORKERS)
def test_ac18_each_worker_may_open_the_five_pages(
    batch: int, person: str, request: pytest.FixtureRequest
) -> None:
    client = client_of(request.getfixturevalue(person))

    for action in ACTIONS:
        assert client.get(batch_page(batch, action)).status_code == 200, action


@pytest.mark.parametrize("action", ACTIONS)
def test_s5_1_the_wrong_method_is_405(
    tech_client: Client, batch: int, action: str
) -> None:
    assert tech_client.put(batch_page(batch, action)).status_code == 405


def test_s5_1_an_unknown_batch_is_404(tech_client: Client) -> None:
    assert tech_client.get(batch_page(999_999, "count")).status_code == 404


def test_s5_1_there_is_no_page_for_another_action(
    tech_client: Client, batch: int
) -> None:
    # Transfer has its own page since U1.6; Correction never has one.
    assert tech_client.get(batch_page(batch, "correction")).status_code == 404
