"""U1.2 AC1, AC9, AC11, AC12, AC14, AC17, design §5, §6, §8, §10: the pages.

The plant page offers the Admin one button per open move and shows every
role the status history and "Promoted by". Each move has a confirm page at
`/plants/<id>/<move>/`; its answers follow U1.1: done is 302 (plain) or 204
with `HX-Redirect` (HTMX) and a message; a refusal is 200 with the page or
422 with the form. Anyone but the Admin gets the 403 page.

Contracts G2 fixed: the form fields are `from_status`, `previewed_sku`,
`reason_code` and `note`; the move buttons are links to the confirm pages;
the "taken meanwhile" words follow §4.3 ("PHL002 promoted to Portfolio
(PHL001 was taken meanwhile).").
"""

import html
import re

import pytest
from django.contrib.auth.models import User
from django.test import Client

from cucumber.accounts.tests.helpers import Response, redirect_target, text
from cucumber.core.tests.rows import give_sku, insert
from cucumber.core.tests.trail import NO_LONGER_GROWN, as_system
from cucumber.ids.formats import plant_id
from cucumber.plants.lifecycle import Move, change_status
from cucumber.plants.search import search_plants
from cucumber.plants.services import reclassify_genus
from cucumber.plants.tests.conftest import (
    ALLOWED,
    FROM_FOR,
    NON_ADMINS,
    a_change,
    history_of,
    plant_in,
    status_of,
)

pytestmark = pytest.mark.django_db

HTMX = {"HX-Request": "true"}
NOTE = "checked by hand"
FIELDS = {
    Move.PROMOTE: {"from_status", "previewed_sku"},
    Move.DEMOTE: {"from_status", "note"},
    Move.RETIRE: {"from_status", "reason_code", "note"},
    Move.BRING_BACK: {"from_status", "note"},
    Move.VOID: {"from_status", "reason_code", "note"},
}


def client_of(who: User) -> Client:
    client = Client()
    client.force_login(who)
    return client


def page_of(plant: int, move: str = "") -> str:
    return f"/plants/{plant}/" + (f"{move}/" if move else "")


def words(response: Response) -> str:
    """The page's text without tags, spaces collapsed."""
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", text(response))).split())


def field_names(response: Response) -> set[str]:
    found = re.findall(
        r'<(?:input|select|textarea)[^>]*name="([a-z_]+)"', text(response)
    )
    return set(found) - {"csrfmiddlewaretoken", "q"}


def move_links(response: Response, plant: int) -> list[Move]:
    """The move buttons on the plant page, in page order."""
    html = text(response)
    found = re.findall(rf'href="/plants/{plant}/([a-z-]+)/"', html)
    return [Move(name) for name in found if name in set(Move)]


@pytest.fixture
def admin_client(admin: User) -> Client:
    return client_of(admin)


# --------------------------------------------- the plant page (AC9, AC11)
@pytest.mark.parametrize("status", list(ALLOWED))
def test_ac9_the_admin_sees_one_button_per_open_move_in_order(
    admin_client: Client, user: int, status: str
) -> None:
    plant = plant_in(status, user)
    order = [Move.PROMOTE, Move.DEMOTE, Move.BRING_BACK, Move.RETIRE, Move.VOID]

    shown = move_links(admin_client.get(page_of(plant)), plant)

    assert shown == [move for move in order if move in ALLOWED[status]]


def test_d42_a_supervisor_sees_only_the_promote_button_and_can_use_it(
    supervisor: User, user: int
) -> None:
    plant = plant_in("collection", user)
    client = client_of(supervisor)

    assert move_links(client.get(page_of(plant)), plant) == [Move.PROMOTE]
    assert client.get(page_of(plant, Move.PROMOTE)).status_code == 200
    posted = {"from_status": "collection", "previewed_sku": "PHL001"}
    assert client.post(page_of(plant, Move.PROMOTE), posted).status_code == 302
    assert status_of(plant) == ("portfolio", "PHL001")


@pytest.mark.parametrize("move", [m for m in Move if m is not Move.PROMOTE])
def test_d42_a_supervisor_gets_403_on_every_other_move_page(
    move: Move, supervisor: User, user: int
) -> None:
    plant = plant_in(FROM_FOR[move], user)
    client = client_of(supervisor)

    assert client.get(page_of(plant, move)).status_code == 403
    assert client.post(page_of(plant, move), {}).status_code == 403


@pytest.mark.parametrize("person", ["tech", "read_only"])
def test_ac11_no_one_else_sees_a_move_button(
    person: str, user: int, request: pytest.FixtureRequest
) -> None:
    plant = plant_in("collection", user)
    client = client_of(request.getfixturevalue(person))

    assert move_links(client.get(page_of(plant)), plant) == []


# ------------------------------------------------- confirm pages (AC1, AC17)
def test_ac1_promote_shows_the_sku_the_plant_will_get(
    admin_client: Client, user: int
) -> None:
    plant = plant_in("collection", user, full_name="erubescens 'Pink Princess'")

    response = admin_client.get(page_of(plant, Move.PROMOTE))

    assert response.status_code == 200
    assert "no-store" in response["Cache-Control"]
    shown = words(response)
    assert "Philodendron erubescens 'Pink Princess'" in shown
    assert "will be PHL001 in the Portfolio." in shown


def test_ac3_promote_shows_the_sku_the_plant_keeps(
    admin_client: Client, user: int
) -> None:
    plant = plant_in("collection", user, sku="PHL004")

    assert "keeps PHL004" in words(admin_client.get(page_of(plant, Move.PROMOTE)))


@pytest.mark.parametrize(
    ("status", "move", "sku", "says"),
    [
        ("portfolio", Move.DEMOTE, "PHL004", "PHL004 goes back to Collection."
         " It keeps its SKU."),
        ("portfolio", Move.RETIRE, "PHL004", "PHL004 is retired. It keeps its name,"
         " number and SKU."),
        ("retired", Move.BRING_BACK, None, "{plt} comes back as Collection."),
        ("collection", Move.VOID, None, "{plt} is voided: entered in error. Its name"
         " is free again; its number stays."),
    ],
    ids=["demote", "retire", "bring-back", "void"],
)  # fmt: skip
def test_s5_2_each_confirm_page_says_what_will_happen(
    admin_client: Client, user: int, status: str, move: Move, sku: str | None,
    says: str,
) -> None:  # fmt: skip
    plant = plant_in(status, user, sku=sku)

    shown = words(admin_client.get(page_of(plant, move)))

    assert says.format(plt=plant_id(plant)) in shown


@pytest.mark.parametrize("move", list(Move))
def test_s5_2_each_confirm_page_asks_its_fields(
    admin_client: Client, user: int, move: Move
) -> None:
    status = next(s for s, moves in ALLOWED.items() if move in moves)
    plant = plant_in(status, user, sku="PHL004" if status == "portfolio" else None)

    response = admin_client.get(page_of(plant, move))

    assert field_names(response) == FIELDS[move]
    assert re.search(rf'name="from_status"[^>]*value="{status}"', text(response))


def test_q1_retire_offers_the_retire_list_only(admin_client: Client, user: int) -> None:
    plant = plant_in("collection", user)

    shown = words(admin_client.get(page_of(plant, Move.RETIRE)))

    assert "No longer grown" in shown and "Mother plant lost" in shown
    assert "Wrong batch" not in shown


def test_s5_2_a_move_not_open_lands_on_the_plant_with_the_words(
    admin_client: Client, user: int
) -> None:
    plant = plant_in("collection", user)

    response = admin_client.get(page_of(plant, Move.DEMOTE), follow=True)

    assert response.redirect_chain[-1][0] == page_of(plant)
    assert "A Collection plant can't be demoted." in words(response)


def test_s10_a_word_that_is_not_a_move_is_a_404(
    admin_client: Client, user: int
) -> None:
    plant = plant_in("collection", user)

    assert admin_client.get(page_of(plant, "frobnicate")).status_code == 404


def test_s10_an_unknown_plant_is_a_404(admin_client: Client) -> None:
    assert admin_client.get(page_of(999_999, Move.RETIRE)).status_code == 404


def test_s10_another_method_is_a_405(admin_client: Client, user: int) -> None:
    plant = plant_in("collection", user)

    assert admin_client.put(page_of(plant, Move.RETIRE)).status_code == 405


@pytest.mark.parametrize(
    ("person", "move"),
    [
        (person, move)
        for person in NON_ADMINS
        for move in Move
        if (person, move) != ("supervisor", Move.PROMOTE)  # D-42
    ],
    ids=lambda v: str(v),
)
@pytest.mark.parametrize("method", ["get", "post"])
def test_ac11_anyone_else_gets_the_403_page_and_nothing_changes(
    person: str, method: str, move: Move, user: int, request: pytest.FixtureRequest
) -> None:
    status = FROM_FOR[move]
    plant = plant_in(status, user, sku="PHL004" if status == "portfolio" else None)
    before = status_of(plant)
    client = client_of(request.getfixturevalue(person))
    fields = {"from_status": status, "reason_code": NO_LONGER_GROWN, "note": NOTE}

    response = getattr(client, method)(page_of(plant, move), fields)

    assert response.status_code == 403
    assert status_of(plant) == before
    assert history_of(plant) == []


# --------------------------------------------------------- the answers (§5.2)
def test_ac2_a_plain_promote_lands_on_the_plant_with_its_sku(
    admin_client: Client, user: int
) -> None:
    plant = plant_in("collection", user)

    response = admin_client.post(
        page_of(plant, Move.PROMOTE),
        {"from_status": "collection", "previewed_sku": "PHL001"},
    )

    assert response.status_code == 302
    assert redirect_target(response)[0] == page_of(plant)
    landed = words(admin_client.get(page_of(plant)))
    assert "PHL001 promoted to Portfolio." in landed
    assert status_of(plant) == ("portfolio", "PHL001")


def test_ac2_an_htmx_move_is_a_204_with_hx_redirect(
    admin_client: Client, user: int
) -> None:
    plant = plant_in("collection", user)

    response = admin_client.post(
        page_of(plant, Move.RETIRE),
        {"from_status": "collection", "reason_code": NO_LONGER_GROWN, "note": NOTE},
        headers=HTMX,
    )

    assert response.status_code == 204
    assert response["HX-Redirect"] == page_of(plant)


def test_g4_a_made_up_previewed_sku_is_not_reported_as_taken(
    admin_client: Client, user: int
) -> None:
    plant = plant_in("collection", user)

    response = admin_client.post(
        page_of(plant, Move.PROMOTE),
        {"from_status": "collection", "previewed_sku": "XYZ999"},
        follow=True,
    )

    assert "PHL001 promoted to Portfolio." in words(response)


def test_s4_3_a_number_taken_meanwhile_is_said(admin_client: Client, user: int) -> None:
    plant = plant_in("collection", user)
    give_sku(plant_in("collection", user, full_name="Other"), "PHL001", user)

    response = admin_client.post(
        page_of(plant, Move.PROMOTE),
        {"from_status": "collection", "previewed_sku": "PHL001"},
        follow=True,
    )

    assert "PHL002 promoted to Portfolio (PHL001 was taken meanwhile)." in words(
        response
    )


@pytest.mark.parametrize(
    ("status", "move", "sku", "done"),
    [
        ("portfolio", Move.DEMOTE, "PHL004", "PHL004 demoted to Collection."),
        ("portfolio", Move.RETIRE, "PHL004", "PHL004 retired."),
        ("retired", Move.BRING_BACK, None, "{plt} brought back as Collection."),
        ("collection", Move.VOID, None, "{plt} voided."),
    ],
    ids=["demote", "retire", "bring-back", "void"],
)
def test_s8_each_move_says_it_was_done(
    admin_client: Client,
    user: int,
    status: str,
    move: Move,
    sku: str | None,
    done: str,
) -> None:
    plant = plant_in(status, user, sku=sku)
    reason = {"retire": NO_LONGER_GROWN, "void": "void_duplicate_entry"}.get(move, "")

    response = admin_client.post(
        page_of(plant, move),
        {"from_status": status, "reason_code": reason, "note": NOTE},
        follow=True,
    )

    assert done.format(plt=plant_id(plant)) in words(response)


def test_ac12_a_second_tap_lands_on_the_plant_with_the_same_message(
    admin_client: Client, user: int
) -> None:
    plant = plant_in("collection", user)
    fields = {"from_status": "collection", "previewed_sku": "PHL001"}
    admin_client.post(page_of(plant, Move.PROMOTE), fields)
    admin_client.get(page_of(plant))  # reads the first tap's message

    again = admin_client.post(page_of(plant, Move.PROMOTE), fields, follow=True)

    assert again.redirect_chain[-1][0] == page_of(plant)
    assert words(again).count("PHL001 promoted to Portfolio.") == 1
    assert len(history_of(plant)) == 1


@pytest.mark.parametrize(("headers", "code"), [({}, 200), (HTMX, 422)])
def test_q1_a_missing_note_is_said_under_the_note(
    admin_client: Client, user: int, headers: dict[str, str], code: int
) -> None:
    plant = plant_in("collection", user)

    response = admin_client.post(
        page_of(plant, Move.RETIRE),
        {"from_status": "collection", "reason_code": NO_LONGER_GROWN, "note": ""},
        headers=headers,
    )

    assert response.status_code == code
    assert "Say why." in words(response)
    assert status_of(plant)[0] == "collection"


@pytest.mark.parametrize(("headers", "code"), [({}, 200), (HTMX, 422)])
def test_ac12_a_stale_page_shows_the_words_and_only_cancel(
    admin_client: Client, user: int, headers: dict[str, str], code: int
) -> None:
    plant = plant_in("retired", user)

    response = admin_client.post(
        page_of(plant, Move.PROMOTE),
        {"from_status": "collection", "previewed_sku": "PHL001"},
        headers=headers,
    )

    assert response.status_code == code
    assert "This plant is now Retired. Reload to see it." in words(response)
    assert re.search(r"<button[^>]*\bdisabled\b[^>]*>\s*Confirm", text(response))
    assert status_of(plant) == ("retired", None)


# ------------------------------------------------------ history (AC14)
def test_ac14_the_history_is_newest_first_with_who_and_why(
    admin: User, read_only: User, user: int
) -> None:
    plant = plant_in("collection", user)
    change_status(admin, plant, a_change(Move.PROMOTE, "collection"))
    change_status(
        admin, plant, a_change(Move.RETIRE, "portfolio", note="rot after the flood")
    )

    shown = words(client_of(read_only).get(page_of(plant)))

    assert "Status history" in shown
    retired = shown.index("Portfolio → Retired")
    promoted = shown.index("Collection → Portfolio")
    assert retired < promoted
    assert "No longer grown: rot after the flood" in shown
    assert "PHL001 assigned" in shown


def test_ac14_promoted_by_names_the_admin(admin: User, tech: User, user: int) -> None:
    plant = plant_in("collection", user)
    change_status(admin, plant, a_change(Move.PROMOTE, "collection"))

    shown = words(client_of(tech).get(page_of(plant)))

    assert "Promoted by admin" in shown


def test_s6_2_a_genus_change_reads_genus_reclassified(
    admin: User, tech: User, user: int
) -> None:
    plant = plant_in("collection", user)
    with as_system():
        insert("genera", {"code": "ANT", "name": "Anthurium", "active": True}, "code")
    reclassify_genus(admin, plant, "ANT")

    assert "Genus reclassified" in words(client_of(tech).get(page_of(plant)))


def test_s6_2_no_history_no_section(tech: User, user: int) -> None:
    plant = plant_in("collection", user)

    shown = words(client_of(tech).get(page_of(plant)))

    assert "Status history" not in shown
    assert "Promoted by" not in shown


def test_ac15_a_promoted_plant_is_found_by_its_sku_and_listed_by_it(
    admin_client: Client, user: int
) -> None:
    plant = plant_in("collection", user, full_name="gloriosum")
    admin_client.post(
        page_of(plant, Move.PROMOTE),
        {"from_status": "collection", "previewed_sku": "PHL001"},
    )

    opened = search_plants("PHL001").opens
    listed = words(admin_client.get("/plants/"))

    assert opened is not None and opened.pk == plant
    assert "PHL001" in listed and "gloriosum" in listed
