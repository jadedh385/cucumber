"""U1.4a Q5 b, design §3.2, §3.3: `sale_channels` is a list the Admin edits,
the same shape as `container_types`.

The shared U0.9 list tests (labels, adding, switching off and on, the trail,
the writers as the app) run over every list named in `support.py`; these
tests check `sale_channels` is named there, so they cover it too, and that
the Admin finds it on the Lists page.

Red until G3: `ListName` has no `SALE_CHANNELS`, and the list doesn't exist.
"""

import pytest
from django.contrib.auth.models import User
from django.test import Client

from cucumber.batches.tests.test_batch_pages import client_of, words
from cucumber.references.lists import EDITABLE_TABLES, ListName
from cucumber.references.reading import TABLES
from cucumber.references.tests import support

pytestmark = pytest.mark.django_db

NAME = "sale_channels"


def named(names: object) -> set[str]:
    return {str(getattr(name, "value", name)) for name in names}  # type: ignore[attr-defined]


def test_q5_sale_channels_is_a_list_name() -> None:
    assert NAME in named(ListName)
    assert NAME in EDITABLE_TABLES
    assert NAME in named(TABLES)


@pytest.mark.parametrize("table", ["SEEDED", "LABEL_RULE", "ADDABLE", "SWITCHABLE"])
def test_s3_2_the_shared_list_tests_cover_sale_channels(table: str) -> None:
    assert NAME in named(getattr(support, table))


def test_s3_2_its_bad_label_is_refused_by_its_own_rule() -> None:
    by_name = {str(name.value): rule for name, rule in support.LABEL_RULE.items()}

    assert by_name[NAME] == "sale_channels_label_valid"


@pytest.fixture
def admin_client(admin: User) -> Client:
    return client_of(admin)


def test_q5_the_admin_finds_sale_channels_on_the_lists_page(
    admin_client: Client,
) -> None:
    shown = words(admin_client.get("/lists/"))

    assert "Sale channels" in shown


def test_q5_the_admin_opens_a_seeded_channel(admin_client: Client) -> None:
    response = admin_client.get(f"/lists/{NAME}/shopify/")

    assert response.status_code == 200
    assert "Shopify" in words(response)
