"""U5.7 AC8, AC15: what the code may name, read as text.

AC8 (D-34): the reserved number is taken off stock in one module. Only these
files may name the ledger's read; pages show the rows availability returns.
AC15: the reservation module names no sales platform; channels are list entries.
"""

import re

import pytest

from cucumber.batches.tests.test_availability_in_one_place import app_sources

LEDGER, SERVICES = "reservations/ledger.py", "reservations/services.py"
AVAILABILITY = "batches/availability.py"
PLATFORMS = [
    "zoho",
    "shopify",
    "shopee",
    "lazada",
    "facebook",
    "instagram",
    "tiktok",
    "woocommerce",
]


def files_naming(name: str) -> set[str]:
    pattern = re.compile(rf"\b{name}\b")
    return {path for path, text in app_sources().items() if pattern.search(text)}


def test_ac8_only_availability_and_the_services_read_the_ledger() -> None:
    assert files_naming("open_orders") <= {LEDGER, SERVICES, AVAILABILITY}


def test_ac8_availability_is_where_the_reserved_plants_are_taken_off() -> None:
    assert "open_orders" in app_sources()[AVAILABILITY]


@pytest.mark.parametrize("platform", PLATFORMS)
def test_ac15_the_reservation_module_names_no_platform(platform: str) -> None:
    mine = {
        path: text
        for path, text in app_sources().items()
        if path.startswith("reservations/")
    }

    assert {LEDGER, SERVICES} <= set(mine)
    assert [path for path, text in mine.items() if platform in text.lower()] == []
