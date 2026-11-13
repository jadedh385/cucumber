"""U1.4b §5.5: the "Done by" choices.

Active staff whose role may log work (the query `active_workers` uses),
ordered by name. Red until G3: `worker_choices` is a stub.
"""

import pytest
from django.contrib.auth.models import User

from cucumber.accounts.services import worker_choices

pytestmark = pytest.mark.django_db


def ids() -> list[int]:
    return [pk for pk, _ in worker_choices()]


def test_every_role_that_may_log_work_is_offered(
    tech: User, supervisor: User, admin: User
) -> None:
    assert set(ids()) == {tech.pk, supervisor.pk, admin.pk}


def test_read_only_and_no_role_are_not_offered(
    tech: User, read_only: User, no_role: User
) -> None:
    assert ids() == [tech.pk]


def test_a_switched_off_account_is_not_offered(
    tech: User, deactivated_tech: User
) -> None:
    assert ids() == [tech.pk]


def test_choices_are_ordered_by_name(
    tech: User, other_tech: User, supervisor: User, admin: User
) -> None:
    names = [name for _, name in worker_choices()]

    assert names == sorted(names, key=str.casefold)
    assert len(names) == 4
