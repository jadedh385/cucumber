"""U5.7 AC10, AC12–AC14, design §4–§6: the three pages, and what the plant,
list, sale and Home pages say about reservations.

Contracts settled at G2 (design §14): the fields are `qty`, `sale_channel`,
`order_id` (Reserve) and `qty`, `reason` (Release), each with `operation_id`
and `step` (`check`, `save`, `change`) as on the log pages. Reserve lands on the
plant's page, Release on `/reservations/`. The plant page and the sale page have
a `<section id="reservations">`. Home has a Reservations tile.
"""

import re

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext

from cucumber.accounts.tests.helpers import Response, redirect_target, text
from cucumber.batches.tests.available_stock import now_status, plants_at, portfolio
from cucumber.batches.tests.test_batch_pages import (
    HTMX,
    batch_page,
    client_of,
    field_names,
    links,
    words,
)
from cucumber.batches.tests.test_log_pages import log_form
from cucumber.core.dates import bangkok_today, day_words
from cucumber.core.refusals import message_for
from cucumber.core.tests.stock import live_count
from cucumber.plants.tests.test_availability_pages import row_of
from cucumber.reservations.services import ReleaseReason
from cucumber.reservations.tests.support import (
    LINE,
    RESERVATIONS,
    SHOPIFY,
    listed,
    open_of,
    orders_of,
    release_form,
    release_url,
    reserve_form,
    reserve_url,
    reserved,
    rows_written,
    sold,
    vessels_at_p4,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("reservations_on")]

ORDER = (SHOPIFY, "so-1")
WARNING = "This takes plants reserved for another order, which will be short."
ROLES = ["admin", "supervisor", "tech", "read_only"]
MAY_NOT_RESERVE = ["tech", "read_only"]


@pytest.fixture
def client(supervisor: User) -> Client:
    return client_of(supervisor)


def plant_page(client: Client, plant: int) -> Response:
    return client.get(f"/plants/{plant}/")


def section(response: Response) -> str:
    """The open reservations on a plant or sale page, as read."""
    found = re.search(
        r'<section id="reservations".*?</section>', text(response), re.DOTALL
    )
    assert found, "no reservations section"
    return " ".join(re.sub(r"<[^>]+>", " ", found.group(0)).split())


# --------------------------------------------------------- the Reserve page (§4)
def test_s4_the_reserve_page_asks_for_channel_order_and_how_many(
    client: Client, held: int
) -> None:
    response = client.get(reserve_url(held))

    assert response.status_code == 200
    assert "Reserve PHL004" in words(response)
    assert field_names(response) == {
        "qty",
        "sale_channel",
        "order_id",
        "operation_id",
        "step",
    }
    assert f"/plants/{held}/" in links(response)


def test_s4_the_reserve_check_step_says_what_will_be_saved_and_saves_nothing(
    client: Client, held: int, stock: int
) -> None:
    before = rows_written()

    response = client.post(reserve_url(held), reserve_form(5, step="check"))

    shown = words(response)
    assert "5 plants of PHL004 will be reserved (Shopify, order SO-1)." in shown
    assert "will be short" not in shown
    assert rows_written() == before


def test_f8_the_reserve_check_step_says_how_many_it_will_be_short(
    client: Client, held: int, stock: int
) -> None:
    response = client.post(reserve_url(held), reserve_form(15, step="check"))

    assert "Only 12 free: this order will be short by 3." in words(response)


def test_s4_a_saved_reservation_lands_on_the_plant_page_and_says_so(
    client: Client, held: int, stock: int
) -> None:
    response = client.post(reserve_url(held), reserve_form(5))

    assert redirect_target(response)[0] == f"/plants/{held}/"
    assert open_of(held) == {ORDER: 5}
    shown = words(plant_page(client, held))
    assert "5 plants reserved on PHL004 for order SO-1." in shown


def test_s4_one_plant_reads_in_the_singular(
    client: Client, held: int, stock: int
) -> None:
    client.post(reserve_url(held), reserve_form(1))

    shown = words(plant_page(client, held))

    assert "1 plant reserved on PHL004 for order SO-1." in shown


def test_s4_htmx_gets_a_redirect_header_after_a_save(client: Client, held: int) -> None:
    response = client.post(reserve_url(held), reserve_form(5), headers=HTMX)

    assert response.status_code == 204
    assert response["HX-Redirect"] == f"/plants/{held}/"


@pytest.mark.parametrize(
    ("changes", "rule"),
    [
        ({"qty": "0"}, "reservation_qty_range"),
        ({"qty": ""}, "reservation_qty_range"),
        ({"qty": "2.5"}, "reservation_qty_range"),
        ({"sale_channel": ""}, "sale_channel_required"),
        ({"order_id": " "}, "sale_order_id_valid"),
        ({"order_id": "so-9"}, "reservation_exists"),
    ],
)
@pytest.mark.parametrize("step", ["check", "save"])
def test_s6_a_refused_reservation_keeps_the_answers_and_says_why(
    client: Client,
    supervisor: User,
    held: int,
    changes: dict[str, str],
    rule: str,
    step: str,
) -> None:
    reserved(supervisor, held, 1, "SO-9")
    before = rows_written()
    form = reserve_form(5, step=step, **changes)

    plain = client.post(reserve_url(held), form)
    htmx = client.post(reserve_url(held), form, headers=HTMX)

    assert (plain.status_code, htmx.status_code) == (200, 422)
    assert message_for(rule) in words(plain)
    assert message_for(rule) in words(htmx)
    assert "<html" not in text(htmx)
    assert rows_written() == before


def test_s6_a_closed_plant_s_reserve_page_says_so_with_no_form(
    client: Client, held: int
) -> None:
    now_status(held, "retired")

    response = client.get(reserve_url(held))

    assert "This plant takes no new reservations." in words(response)
    assert "qty" not in field_names(response)


def test_s4_an_unknown_plant_or_reservation_is_not_found(
    client: Client, held: int
) -> None:
    assert client.get(reserve_url(held)).status_code == 200  # the page exists
    assert client.get(reserve_url(999_999)).status_code == 404
    assert client.get(release_url(999_999)).status_code == 404


# --------------------------------------------------------- the Release page (§4)
def test_s4_the_release_page_offers_all_that_is_open(
    client: Client, supervisor: User, tech: User, held: int, stock: int
) -> None:
    reservation = reserved(supervisor, held, 5)
    sold(tech, stock, 2)

    response = client.get(release_url(reservation))

    assert field_names(response) == {"qty", "reason", "operation_id", "step"}
    assert re.search(r'<input[^>]*name="qty"[^>]*value="3"', text(response))
    offered = set(re.findall(r'<option value="([a-z]+)"', text(response)))
    assert offered == {str(reason) for reason in ReleaseReason}


def test_s4_the_release_check_step_says_what_stays_reserved(
    client: Client, supervisor: User, held: int
) -> None:
    reservation = reserved(supervisor, held, 5)
    before = rows_written()

    response = client.post(release_url(reservation), release_form(3, step="check"))

    assert (
        "3 plants will be released from Shopify, order SO-1. 2 stay reserved."
    ) in words(response)
    assert rows_written() == before


def test_s4_a_saved_release_lands_on_the_reservations_page_and_says_so(
    client: Client, supervisor: User, held: int
) -> None:
    reservation = reserved(supervisor, held, 5)

    response = client.post(release_url(reservation), release_form(3))

    assert redirect_target(response)[0] == RESERVATIONS
    assert open_of(held) == {ORDER: 2}
    assert "3 plants released from order SO-1." in words(listed(client))


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"qty": "6"}, "Only 5 still reserved."),
        ({"qty": "0"}, "Enter a whole number, 1 or more."),
        ({"reason": ""}, "Choose a reason."),
    ],
)
def test_s6_a_refused_release_says_why(
    client: Client,
    supervisor: User,
    held: int,
    changes: dict[str, str],
    message: str,
) -> None:
    reservation = reserved(supervisor, held, 5)

    response = client.post(release_url(reservation), release_form(5, **changes))

    assert response.status_code == 200
    assert message in words(response)
    assert open_of(held) == {ORDER: 5}


def test_s6_a_closed_reservation_s_page_says_so_with_no_form(
    client: Client, supervisor: User, tech: User, held: int, stock: int
) -> None:
    """A stale link: the order was packed meanwhile."""
    reservation = reserved(supervisor, held, 5)
    sold(tech, stock, 5)

    response = client.get(release_url(reservation))

    assert "Only 0 still reserved." in words(response)
    assert "qty" not in field_names(response)


# ------------------------------------------------------ the Reservations page (AC13)
def test_ac13_each_row_says_plant_how_many_short_order_and_since(
    client: Client, supervisor: User, held: int, stock: int
) -> None:
    reservation = reserved(supervisor, held, 14, "SO-112")

    response = listed(client)

    shown = words(response)
    for part in ("PHL004", "14 plants", "Short by 2", "Shopify, order SO-112"):
        assert part in shown
    assert f"Since {day_words(bangkok_today())}" in shown
    assert {release_url(reservation), f"/plants/{held}/"} <= links(response)


def test_ac13_short_orders_come_first(
    client: Client, supervisor: User, held: int, stock: int
) -> None:
    reserved(supervisor, held, 12, "FITS")
    reserved(supervisor, held, 1, "TOO-MANY")

    shown = words(listed(client))

    assert shown.index("TOO-MANY") < shown.index("FITS")
    assert shown.count("Short by") == 1


def test_f4_an_estimate_is_marked(
    client: Client, supervisor: User, tech: User, held: int
) -> None:
    reserved(supervisor, held, 9)
    sold(tech, vessels_at_p4(tech, held, 10, per=4), 1)

    assert "about 5 plants" in words(listed(client))


def test_ac13_the_filters_narrow_the_list_and_stay_picked(
    client: Client, supervisor: User, user: int, held: int
) -> None:
    other = portfolio(user, sku="PHL005", full_name="Other")
    reserved(supervisor, held, 1, "AAA", SHOPIFY)
    reserved(supervisor, held, 1, "BBB", LINE)
    reserved(supervisor, other, 1, "CCC", LINE)

    by_plant = listed(client, plant=held)
    by_both = listed(client, plant=held, channel=LINE)

    def shown(response: Response) -> set[str]:
        return {order for order in ("AAA", "BBB", "CCC") if order in words(response)}

    assert shown(listed(client)) == {"AAA", "BBB", "CCC"}
    assert shown(by_plant) == {"AAA", "BBB"}
    assert shown(by_both) == {"BBB"}
    assert re.search(rf'<option value="{held}" selected', text(by_both))
    assert re.search(rf'<option value="{LINE}" selected', text(by_both))


@pytest.mark.parametrize("query", [{"plant": "x"}, {"channel": "nowhere"}])
def test_ac13_a_filter_that_means_nothing_is_ignored(
    client: Client, supervisor: User, held: int, query: dict[str, str]
) -> None:
    reserved(supervisor, held, 1, "AAA")

    response = listed(client, **query)

    assert response.status_code == 200
    assert "AAA" in words(response)


def test_ac13_fifty_a_page_and_the_filter_is_kept(
    client: Client, supervisor: User, held: int
) -> None:
    for n in range(51):
        reserved(supervisor, held, 1, f"SO-{n:03d}")

    first, second = listed(client, plant=held), listed(client, plant=held, page=2)

    assert len(re.findall(r"SO-\d{3}", words(first))) == 50
    assert re.findall(r"SO-\d{3}", words(second)) == ["SO-050"]
    assert "Page 1 of 2" in words(first)
    following = [link for link in links(first) if "page=2" in link]
    assert following and all(f"plant={held}" in link for link in following)


def test_ac13_the_list_s_queries_do_not_grow_with_its_rows(
    client: Client, supervisor: User, user: int, held: int
) -> None:
    reserved(supervisor, held, 1)
    listed(client)  # warm the session
    with CaptureQueriesContext(connection) as few:
        listed(client)
    for n in range(8):
        plant = portfolio(user, sku=f"PHL1{n:02d}", full_name=f"A{n}")
        reserved(supervisor, plant, 1)

    with CaptureQueriesContext(connection) as many:
        response = listed(client)

    assert words(response).count("order SO-1") == 9
    assert len(many) == len(few)


def test_ac13_with_nothing_reserved_the_page_says_so(client: Client) -> None:
    assert "No open reservations." in words(listed(client))


# ------------------------------------------------------------- who (AC14)
@pytest.mark.parametrize("person", ROLES)
def test_ac14_every_role_reads_the_list_and_only_reviewers_get_the_buttons(
    supervisor: User, held: int, person: str, request: pytest.FixtureRequest
) -> None:
    reservation = reserved(supervisor, held, 5)
    client = client_of(request.getfixturevalue(person))

    from_list, from_plant = links(listed(client)), links(plant_page(client, held))

    may_reserve = person not in MAY_NOT_RESERVE
    assert "SO-1" in words(listed(client))
    assert (release_url(reservation) in from_list) is may_reserve
    assert (release_url(reservation) in from_plant) is may_reserve
    assert (reserve_url(held) in from_plant) is may_reserve


@pytest.mark.parametrize("person", MAY_NOT_RESERVE)
def test_ac14_the_forms_are_refused_to_the_others(
    client: Client,
    supervisor: User,
    held: int,
    person: str,
    request: pytest.FixtureRequest,
) -> None:
    reservation = reserved(supervisor, held, 5)
    assert client.get(reserve_url(held)).status_code == 200  # a Supervisor may
    other = client_of(request.getfixturevalue(person))
    before = rows_written()

    for url, form in [
        (reserve_url(held), reserve_form(5, order_id="SO-2")),
        (release_url(reservation), release_form(5)),
    ]:
        assert other.get(url).status_code == 403
        assert other.post(url, form).status_code == 403

    assert rows_written() == before


@pytest.mark.parametrize("person", ROLES)
def test_home_has_a_reservations_tile_for_every_role(
    person: str, request: pytest.FixtureRequest
) -> None:
    client = client_of(request.getfixturevalue(person))

    assert RESERVATIONS in links(client.get("/"))


# --------------------------------------------- the plant page and the list (AC12)
def test_ac12_the_plant_page_and_list_say_how_many_are_reserved(
    client: Client, supervisor: User, held: int, stock: int
) -> None:
    reserved(supervisor, held, 3)

    page = words(plant_page(client, held))

    assert "Available to sell: Yes, 9 plants (3 reserved)" in page
    assert row_of(client.get("/plants/"), held).endswith("Yes · 9 plants (3 reserved)")


def test_ac12_with_nothing_reserved_the_words_are_as_before(
    client: Client, held: int, stock: int
) -> None:
    page = plant_page(client, held)

    assert "Available to sell: Yes, 12 plants" in words(page)
    assert "(0 reserved)" not in words(page)
    assert "No open reservations." in section(page)
    assert row_of(client.get("/plants/"), held).endswith("Yes · 12 plants")


def test_s4_when_every_plant_is_reserved_it_reads_no_and_why(
    client: Client, supervisor: User, held: int, stock: int
) -> None:
    reserved(supervisor, held, 12)

    page = words(plant_page(client, held))

    assert "Available to sell: No (12 reserved)" in page
    assert "All counted plants are reserved." in page
    assert row_of(client.get("/plants/"), held).endswith("No (12 reserved)")


def test_s4_not_available_for_another_reason_does_not_blame_reservations(
    client: Client, supervisor: User, tech: User, user: int
) -> None:
    plant = portfolio(user, minimum=10)
    plants_at(tech, plant, 6)
    reserved(supervisor, plant, 6)

    page = words(plant_page(client, plant))

    assert "Only 6 plants counted; 10 are needed" in page
    assert "All counted plants are reserved." not in page
    assert row_of(client.get("/plants/"), plant).endswith(" No")


def test_ac12_the_plant_page_lists_its_open_reservations(
    client: Client, supervisor: User, user: int, held: int, stock: int
) -> None:
    other = portfolio(user, sku="PHL005", full_name="Other")
    reserved(supervisor, held, 10, "SO-1")
    reserved(supervisor, held, 5, "SO-2", LINE)
    reserved(supervisor, other, 1, "SO-3")

    shown = section(plant_page(client, held))

    assert "Open reservations" in shown
    assert shown.index("Shopify, order SO-1") < shown.index("LINE, order SO-2")
    assert "10 plants" in shown and "Short by 3" in shown
    assert f"Since {day_words(bangkok_today())}" in shown
    assert "SO-3" not in shown


def test_f8_a_closed_plant_has_no_reserve_button(
    client: Client, supervisor: User, held: int
) -> None:
    reservation = reserved(supervisor, held, 5)
    now_status(held, "retired")

    found = links(plant_page(client, held))

    assert reserve_url(held) not in found
    assert release_url(reservation) in found


# ------------------------------------------------------------ the sale page (AC10)
def test_f9_the_sale_page_lists_the_plant_s_open_reservations(
    supervisor: User, tech: User, held: int, stock: int
) -> None:
    """So the order ID can be copied. Only the Sale page has them."""
    reserved(supervisor, held, 5, "SO-1")
    client = client_of(tech)

    shown = section(client.get(batch_page(stock, "sale")))

    assert "Shopify, order SO-1" in shown and "5 plants" in shown
    assert 'id="reservations"' not in text(client.get(batch_page(stock, "out")))


@pytest.mark.parametrize("headers", [{}, HTMX], ids=["plain", "htmx"])
def test_ac10_the_sale_check_step_warns_and_save_still_works(
    supervisor: User, tech: User, held: int, stock: int, headers: dict[str, str]
) -> None:
    reserved(supervisor, held, 10, "SO-1")
    client, url = client_of(tech), batch_page(stock, "sale")
    asked = {"order_id": "WALK-IN"}

    checked = client.post(
        url, log_form("sale", 5, step="check", **asked), headers=headers
    )
    assert WARNING in words(checked)
    assert 'value="save"' in text(checked)
    saved = client.post(url, log_form("sale", 5, **asked))

    assert redirect_target(saved)[0] == batch_page(stock)
    assert live_count(stock) == 7


def test_ac10_packing_the_reserved_order_does_not_warn(
    supervisor: User, tech: User, held: int, stock: int
) -> None:
    reserved(supervisor, held, 5, "SO-1")
    reserved(supervisor, held, 7, "SO-2")
    client, url = client_of(tech), batch_page(stock, "sale")

    own = client.post(url, log_form("sale", 5, step="check", order_id="so-1"))
    other = client.post(url, log_form("sale", 5, step="check", order_id="WALK-IN"))

    assert WARNING not in words(own)
    assert WARNING in words(other)


def test_ac11_a_repeated_sale_is_refused_under_the_order_id(
    tech: User, held: int, stock: int
) -> None:
    sold(tech, stock, 1, "SO-1")
    client, url = client_of(tech), batch_page(stock, "sale")

    for step in ("check", "save"):
        response = client.post(url, log_form("sale", 1, step=step, order_id="so-1"))
        assert (
            "This order already has a sale from this batch. A Supervisor can"
            " correct that sale's quantity,"
            " then release anything still reserved."
        ) in words(response)

    assert live_count(stock) == 11
    assert orders_of(held) == ()


def test_g4_the_warning_matches_the_order_id_as_it_will_be_saved(
    supervisor: User, tech: User, held: int, stock: int
) -> None:
    """A pasted no-break space is tidied away on save, so it is the same order."""
    reserved(supervisor, held, 12, "SO 1")
    asked = log_form("sale", 5, step="check", order_id="SO\xa01")

    checked = client_of(tech).post(batch_page(stock, "sale"), asked)

    assert 'value="save"' in text(checked)
    assert WARNING not in words(checked)
