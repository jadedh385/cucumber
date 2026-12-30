"""U5.7 Q5 (design §3): the off switch, the Waffle flag `reservations`.

Off, nobody meets the unit: the pages are not there, nothing is taken off or
warned about, and the rows are kept. The duplicate-sale guard stays on.
"""

import pytest
from django.contrib.auth.models import User
from django.core.management import call_command
from waffle.models import Flag

from cucumber.batches.availability import sellable_detail, short_after_sale
from cucumber.batches.models import Batch
from cucumber.batches.tests.available_stock import units_of
from cucumber.batches.tests.test_batch_pages import (
    batch_page,
    client_of,
    links,
    words,
)
from cucumber.core.tests.rows import as_system
from cucumber.core.tests.stock import refused
from cucumber.reservations.ledger import FLAG, is_on
from cucumber.reservations.tests.support import (
    RESERVATIONS,
    SHOPIFY,
    open_of,
    release_form,
    release_url,
    reserve_form,
    reserve_url,
    reserved,
    rows_written,
    sold,
    switch,
)

pytestmark = pytest.mark.django_db


def test_q5_the_switch_is_read_each_time() -> None:
    switch(on=True)
    assert is_on() is True
    call_command("cucumber_flag", FLAG, "off")
    assert is_on() is False
    call_command("cucumber_flag", FLAG, "on")
    assert is_on() is True


def test_q5_a_missing_flag_is_off() -> None:
    """A flush, or a database from before the unit: never on by accident."""
    switch(on=True)
    assert is_on() is True

    with as_system():
        Flag.objects.all()._raw_delete("default")

    assert is_on() is False


def test_q5_off_takes_nothing_off_and_on_again_counts_the_same_rows(
    supervisor: User, held: int, stock: int
) -> None:
    switch(on=True)
    reserved(supervisor, held, 5)
    assert units_of(held) == 7

    switch(on=False)
    found = sellable_detail(supervisor, [held])[held]
    assert (units_of(held), found.reserved, found.orders) == (12, 0, ())

    switch(on=True)
    assert units_of(held) == 7
    assert open_of(held) == {(SHOPIFY, "so-1"): 5}


def test_q5_off_never_warns(supervisor: User, held: int, stock: int) -> None:
    reserved(supervisor, held, 12)
    batch = Batch.objects.get(pk=stock)
    switch(on=True)
    assert short_after_sale(batch, SHOPIFY, "WALK-IN", 5, 7) is True

    switch(on=False)

    assert short_after_sale(batch, SHOPIFY, "WALK-IN", 5, 7) is False


def test_q5_off_the_pages_are_not_there_and_save_nothing(
    supervisor: User, held: int
) -> None:
    reservation = reserved(supervisor, held, 5)
    client = client_of(supervisor)
    switch(on=True)
    pages = [RESERVATIONS, reserve_url(held), release_url(reservation)]
    assert [client.get(page).status_code for page in pages] == [200, 200, 200]

    switch(on=False)
    before = rows_written()

    assert [client.get(page).status_code for page in pages] == [404, 404, 404]
    posted = client.post(reserve_url(held), reserve_form(1, order_id="SO-2"))
    assert posted.status_code == 404
    posted = client.post(release_url(reservation), release_form(1))
    assert posted.status_code == 404
    assert rows_written() == before


def test_q5_off_no_page_links_to_reservations_or_shows_them(
    supervisor: User, held: int, stock: int
) -> None:
    reserved(supervisor, held, 5)
    client = client_of(supervisor)
    pages = ["/", "/plants/", f"/plants/{held}/", batch_page(stock, "sale")]

    def mentions() -> list[bool]:
        found = [client.get(page) for page in pages]
        return [
            "reserv" in words(page).lower() or "reserve" in " ".join(links(page))
            for page in found
        ]

    switch(on=True)
    assert mentions() == [True, True, True, True]
    switch(on=False)
    assert mentions() == [False, False, False, False]


def test_q5_off_the_same_sale_twice_is_still_refused(tech: User, stock: int) -> None:
    switch(on=False)
    sold(tech, stock, 1, "SO-1")

    with refused("sale_already_recorded"):
        sold(tech, stock, 1, "SO-1")
