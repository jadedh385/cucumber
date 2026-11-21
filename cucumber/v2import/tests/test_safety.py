"""U1.10a safety checks (design §4.3, §6): who may run it, and when.

Each is a small function in `load.py`; the command calls them before it
reads anything (`test_command.py`).
"""

import pytest

from cucumber.core.tests.stock import make_staff, switch_off
from cucumber.v2import.load import (
    ImportRefused,
    check_admin,
    check_app_stopped,
    check_owner_role,
)
from cucumber.v2import.tests.support import ready_database

pytestmark = pytest.mark.django_db(transaction=True)


# ----------------------------------------------------- the account (S8)


def test_s8_an_active_admin_is_accepted() -> None:
    admin = make_staff("importer", "admin")

    assert check_admin(admin.username) == admin


@pytest.mark.parametrize("role", ["tech", "supervisor", "read_only", None])
def test_s8_any_other_role_or_none_is_refused(role: str | None) -> None:
    other = make_staff("not_admin", role)

    with pytest.raises(ImportRefused) as caught:
        check_admin(other.username)

    assert "is not an active Admin" in str(caught.value)


def test_s8_a_deactivated_admin_is_refused() -> None:
    admin = make_staff("importer", "admin")
    switch_off(admin)

    with pytest.raises(ImportRefused):
        check_admin(admin.username)


def test_s8_an_unknown_account_is_refused() -> None:
    with pytest.raises(ImportRefused):
        check_admin("nobody@example.com")


# ----------------------------------------------- the database role (G4)


def test_g4_the_owner_role_is_accepted() -> None:
    check_owner_role()  # the tests connect as the tables' owner


@pytest.mark.usefixtures("as_app_user")
def test_g4_the_app_role_is_refused() -> None:
    with pytest.raises(ImportRefused) as caught:
        check_owner_role()

    assert "cucumber_owner" in str(caught.value)


# ------------------------------------------------------ the app is off


def test_ac15_an_idle_app_connection_is_not_a_running_app(app_db: object) -> None:
    check_app_stopped()  # connected, but between requests


def test_ac15_an_app_session_in_a_transaction_means_stop_the_app_first(
    app_db: object,
) -> None:
    with app_db.transaction():  # type: ignore[attr-defined]
        app_db.execute("SELECT 1")  # type: ignore[attr-defined]
        with pytest.raises(ImportRefused) as caught:
            check_app_stopped()

    assert "Stop the app first" in str(caught.value)


def test_ac15_no_app_session_at_all_is_fine() -> None:
    ready_database()

    check_app_stopped()
