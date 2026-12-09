"""U1.2 AC1–AC4, AC13, AC16, design §4.2 steps 7–10, §4.3: Promote and its SKU.
U1.12 AC1, AC5: a bought plant joins the Portfolio without a Zoho link.

`next_sku` reads the genus's next number without a lock or an insert; the
page shows `preview_sku`; `change_status` issues the SKU only for a plant
that has none (AC3). A bought plant is promoted with or without its link
(U1.12 AC1, AC5).
(A database rule the service didn't foresee: test_status_race.py, AC13.)

Contracts G2 fixed: `next_sku(genus_code) -> str` lives in `ids.issuing`;
`Outcome.sku_issued` is the new SKU, else None.
"""

import pytest
from django.contrib.auth.models import User

from cucumber.core.tests.rows import give_sku, issue_sku, make_vendor
from cucumber.core.tests.trail import audit_mark, only_row
from cucumber.ids.issuing import next_sku
from cucumber.plants.lifecycle import Move, change_status, preview_sku
from cucumber.plants.models import Plant, Sku
from cucumber.plants.services import zoho_link_missing
from cucumber.plants.tests.conftest import (
    a_change,
    history_of,
    plant_in,
    status_of,
)

pytestmark = pytest.mark.django_db

PROMOTE = a_change(Move.PROMOTE, "collection")


def sku_count() -> int:
    return Sku.objects.count()


# ---------------------------------------------------- the next number (§4.3)
def test_ac1_a_genus_s_first_sku_is_001() -> None:
    assert next_sku("PHL") == "PHL001"


def test_ac1_phl005_is_followed_by_phl006(user: int) -> None:
    issue_sku(plant_in("collection", user), "PHL005", user)

    assert next_sku("PHL") == "PHL006"


def test_ac1_phl999_is_followed_by_phl1000(user: int) -> None:
    issue_sku(plant_in("collection", user), "PHL999", user)

    assert next_sku("PHL") == "PHL1000"


def test_next_sku_issues_nothing(user: int) -> None:
    next_sku("PHL")

    assert sku_count() == 0


def test_ac1_the_preview_is_the_next_number_for_a_plant_without_one(
    user: int,
) -> None:
    issue_sku(plant_in("collection", user, full_name="Other"), "PHL005", user)
    plant = Plant.objects.get(pk=plant_in("collection", user))

    assert preview_sku(plant) == "PHL006"


def test_ac1_the_preview_is_the_plant_s_own_sku_when_it_has_one(user: int) -> None:
    plant = Plant.objects.get(pk=plant_in("collection", user, sku="PHL004"))

    assert preview_sku(plant) == "PHL004"


# ------------------------------------------------------------ promote (AC2)
def test_ac2_a_first_promote_issues_the_sku_and_records_it(
    admin: User, user: int
) -> None:
    plant = plant_in("collection", user)

    outcome = change_status(admin, plant, PROMOTE)

    assert (outcome.sku_issued, outcome.already_done) == ("PHL001", False)
    assert status_of(plant) == ("portfolio", "PHL001")
    issued = Sku.objects.get(pk="PHL001")
    assert (issued.plant_id, issued.genus_id, issued.assigned_by_id) == (
        plant,
        "PHL",
        admin.pk,
    )
    [row] = history_of(plant)
    assert (row.from_status, row.to_status, row.sku_assigned) == (
        "collection",
        "portfolio",
        "PHL001",
    )
    assert (row.changed_by_id, row.reason) == (admin.pk, None)


def test_ac2_the_next_number_follows_the_genus_s_highest(
    admin: User, user: int
) -> None:
    give_sku(plant_in("collection", user, full_name="Other"), "PHL005", user)
    plant = plant_in("collection", user)

    assert change_status(admin, plant, PROMOTE).sku_issued == "PHL006"


def test_ac2_the_preview_equals_the_issue_when_alone(admin: User, user: int) -> None:
    plant = plant_in("collection", user)
    shown = preview_sku(Plant.objects.get(pk=plant))

    issued = change_status(admin, plant, a_change(Move.PROMOTE, "collection"))

    assert issued.sku_issued == shown


def test_ac2_a_number_taken_meanwhile_gives_the_next_free_one(
    admin: User, user: int
) -> None:
    plant = plant_in("collection", user)
    shown = preview_sku(Plant.objects.get(pk=plant))
    give_sku(plant_in("collection", user, full_name="Other"), shown, user)

    outcome = change_status(
        admin, plant, a_change(Move.PROMOTE, "collection", previewed_sku=shown)
    )

    assert (shown, outcome.sku_issued) == ("PHL001", "PHL002")


def test_ac3_a_plant_with_an_sku_keeps_it_and_nothing_is_issued(
    admin: User, user: int
) -> None:
    plant = plant_in("collection", user, sku="PHL004")  # promoted, then demoted
    issued_before = sku_count()

    outcome = change_status(admin, plant, PROMOTE)

    assert outcome.sku_issued is None
    assert status_of(plant) == ("portfolio", "PHL004")
    assert sku_count() == issued_before
    assert history_of(plant)[0].sku_assigned is None


def test_a_note_posted_with_a_promote_is_ignored(admin: User, user: int) -> None:
    """Q at G2: the page has no note box for Promote; a forged one is dropped."""
    plant = plant_in("collection", user)

    change_status(admin, plant, a_change(Move.PROMOTE, "collection", note="sneaky"))

    assert status_of(plant)[0] == "portfolio"
    assert history_of(plant)[0].reason is None


# ------------------------------------------- purchases (AC4; U1.12 AC1, AC5)
@pytest.mark.parametrize("who", ["admin", "supervisor"])
@pytest.mark.parametrize(
    ("vendor", "zoho_ref"),
    [(False, "ZR-77"), (True, None), (False, None)],
    ids=["only a reference", "only a vendor", "no link"],
)
def test_u1_12_ac1_a_purchase_without_its_link_is_promoted(
    request: pytest.FixtureRequest,
    user: int,
    who: str,
    vendor: bool,
    zoho_ref: str | None,
) -> None:
    person: User = request.getfixturevalue(who)
    plant = plant_in(
        "collection",
        user,
        source="purchase",
        vendor_id=make_vendor() if vendor else None,
        zoho_ref=zoho_ref,
    )

    outcome = change_status(person, plant, PROMOTE)

    assert outcome.sku_issued is not None
    assert status_of(plant) == ("portfolio", outcome.sku_issued)
    assert len(history_of(plant)) == 1
    assert sku_count() == 1


def test_u1_12_ac5_a_promoted_purchase_stays_on_the_zoho_link_missing_list(
    admin: User, user: int
) -> None:
    plant = plant_in("collection", user, source="purchase")

    change_status(admin, plant, PROMOTE)

    assert plant in {p.pk for p in zoho_link_missing()}


def test_ac4_a_linked_purchase_is_promoted(admin: User, user: int) -> None:
    plant = plant_in(
        "collection", user, source="purchase", vendor_id=make_vendor(), zoho_ref="ZR-1"
    )

    assert change_status(admin, plant, PROMOTE).plant.status == "portfolio"


@pytest.mark.parametrize("source", ["unknown", "gift", "propagated"])
def test_ac4_other_sources_need_no_link(admin: User, user: int, source: str) -> None:
    plant = plant_in("collection", user, source=source)

    assert change_status(admin, plant, PROMOTE).plant.status == "portfolio"


# ------------------------------------------------------------ audit (AC16)
def test_ac16_the_trail_has_the_old_and_new_status_and_sku(
    admin: User, user: int
) -> None:
    plant = plant_in("collection", user)
    mark = audit_mark()

    change_status(admin, plant, PROMOTE)

    row = only_row(mark, "plants")
    assert row.actor_id == admin.pk
    assert row.before is not None and row.after is not None
    assert (row.before["status"], row.before["sku"]) == ("collection", None)
    assert (row.after["status"], row.after["sku"]) == ("portfolio", "PHL001")
