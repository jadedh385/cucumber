"""U1.1 AC5, AC7–AC12, design §6.1, §6.2, §9: `register_plant`.

Every rule is in the service, so it holds for any post (ADR-0001): role and
flag first, then the genus, the name, held/source, the notes, and inside
the transaction the same-name check after a per-name advisory lock. A
refusal writes nothing.

Contracts G2 fixed (design left them open): `register_plant(by, NewPlant)`
returns `(plant, created)`; `NameTaken.plant` is the plant that has the
name; `GenusWordRefused.fixed` is the name without the genus word.
"""

import pytest
from django.contrib.auth.models import Group, User
from waffle.models import Flag

from cucumber.core.refusals import MESSAGES
from cucumber.core.tests.rows import fetch_one, give_sku
from cucumber.core.tests.stock import not_allowed, refused
from cucumber.core.tests.trail import (
    as_system,
    audit_mark,
    audit_rows_since,
    only_row,
)
from cucumber.ids.formats import plant_id
from cucumber.plants.models import Plant, PlantStatus
from cucumber.plants.services import (
    GenusWordRefused,
    NameTaken,
    NewPlant,
    may_add_plants,
    register_plant,
    zoho_link_missing,
)
from cucumber.plants.tests.conftest import (
    OUTSIDE_THE_WINDOW,
    a_plant,
    plant_count,
    plant_made_by,
    set_plants_add,
)

pytestmark = pytest.mark.django_db

ZERO_WIDTH_SPACE = "​"
NO_BREAK_SPACE = " "
NEW_WORDS = {
    "plant_name_too_long": "Keep the name to 200 characters or fewer.",
    "plant_name_chars": (
        "This name has a hidden or control character. Remove it and try again."
    ),
    "plant_note_too_long": "Keep this to 1000 characters or fewer.",
    "plants_add_off": "Adding plants is switched off here for now.",
    "plant_fix_too_late": "The 10 minutes to change this have passed. Ask the Admin.",
}


@pytest.fixture(autouse=True)
def _adding_on(adding_on: None) -> None:
    """Every test here has adding on unless it switches it off itself."""


def nothing_written(plants_before: int, mark: int) -> None:
    assert plant_count() == plants_before
    assert audit_rows_since(mark, "plants") == []


# ----------------------------------------------------------------- saved (AC9)
def test_ac9_a_held_plant_is_saved_as_collection_by_the_person(tech: User) -> None:
    plant, created = register_plant(tech, a_plant())

    stored = Plant.objects.get(pk=plant.pk)
    assert created is True
    assert (stored.genus_id, stored.full_name, stored.status) == (
        "PHL",
        "erubescens 'Pink Princess'",
        PlantStatus.COLLECTION,
    )
    assert (stored.source, stored.created_by_id) == ("gift", tech.pk)


def test_ac9_a_wanted_plant_is_a_candidate_and_needs_no_source(tech: User) -> None:
    plant, _ = register_plant(tech, a_plant(held=False, source=None))

    stored = Plant.objects.get(pk=plant.pk)
    assert (stored.status, stored.source) == (PlantStatus.CANDIDATE, None)


def test_ac9_the_plt_number_comes_from_the_database(tech: User) -> None:
    """The form has no id to give (U0.8: the database numbers every plant)."""
    plant, _ = register_plant(tech, a_plant())

    assert "id" not in NewPlant.__dataclass_fields__
    stored_id = fetch_one(
        "SELECT id FROM plants WHERE genus_code = 'PHL' AND name_key = %s",
        ["erubescens pink princess"],
    )[0]
    assert plant.pk == stored_id


def test_ac9_the_trail_records_the_insert_by_the_person(tech: User) -> None:
    mark = audit_mark()

    plant, _ = register_plant(tech, a_plant())

    row = only_row(mark, "plants")
    assert (row.action, row.actor_id, row.row_pk) == ("insert", tech.pk, str(plant.pk))


def test_ac8_the_name_is_stored_as_typed_after_trimming(tech: User) -> None:
    plant, _ = register_plant(tech, a_plant(full_name="  Erubescens 'PINK Princess'  "))

    assert Plant.objects.get(pk=plant.pk).full_name == "Erubescens 'PINK Princess'"


def test_ac10_a_purchase_asks_for_no_vendor_and_shows_on_the_zoho_list(
    tech: User,
) -> None:
    plant, _ = register_plant(
        tech, a_plant(source="purchase", source_note="Green Leaf Co.")
    )

    stored = Plant.objects.get(pk=plant.pk)
    assert (stored.vendor_id, stored.zoho_ref) == (None, None)
    assert stored.source_note == "Green Leaf Co."
    assert plant.pk in [found.pk for found in zoho_link_missing()]


# ------------------------------------------------------------ who may (AC5)
@pytest.mark.parametrize("person", ["admin", "supervisor", "tech"])
def test_ac5_the_three_working_roles_may_register(
    person: str, request: pytest.FixtureRequest
) -> None:
    who: User = request.getfixturevalue(person)

    _, created = register_plant(who, a_plant())

    assert created


@pytest.mark.parametrize("person", ["read_only", "no_role"])
def test_ac5_read_only_and_no_role_are_refused_by_role(
    person: str, request: pytest.FixtureRequest
) -> None:
    who: User = request.getfixturevalue(person)
    before, mark = plant_count(), audit_mark()

    with not_allowed("role_not_allowed"):
        register_plant(who, a_plant())

    nothing_written(before, mark)


def test_a_deactivated_account_is_refused(deactivated_tech: User) -> None:
    with not_allowed("account_not_active"):
        register_plant(deactivated_tech, a_plant())


# ------------------------------------------------------------- the flag (AC12)
def test_ac12_with_the_flag_off_the_service_refuses(tech: User) -> None:
    set_plants_add(False)
    before, mark = plant_count(), audit_mark()

    with refused("plants_add_off"):
        register_plant(tech, a_plant())

    nothing_written(before, mark)
    assert may_add_plants(tech) is False


def test_ac12_a_missing_flag_is_off(tech: User) -> None:
    with as_system():
        Flag.objects.filter(name="plants_add").delete()

    with refused("plants_add_off"):
        register_plant(tech, a_plant())


def test_ac12_the_flag_on_for_a_group_works_for_that_group_only(
    tech: User, supervisor: User
) -> None:
    set_plants_add(None, [Group.objects.get(name="tech")])

    assert may_add_plants(tech) is True
    assert may_add_plants(supervisor) is False
    with refused("plants_add_off"):
        register_plant(supervisor, a_plant(full_name="gloriosum"))
    assert register_plant(tech, a_plant())[1] is True


@pytest.mark.parametrize("person", ["read_only", "no_role"])
def test_ac12_may_add_plants_is_false_without_the_row_even_with_the_flag_on(
    person: str, request: pytest.FixtureRequest
) -> None:
    assert may_add_plants(request.getfixturevalue(person)) is False


def test_ac12_the_role_is_checked_before_the_flag(read_only: User) -> None:
    set_plants_add(False)

    with not_allowed("role_not_allowed"):
        register_plant(read_only, a_plant())


# ------------------------------------------------------------- genus (AC11)
def test_ac11_a_switched_off_genus_is_refused(
    tech: User, switched_off_genus: str
) -> None:
    before, mark = plant_count(), audit_mark()

    with refused("list_item_inactive"):
        register_plant(tech, a_plant(genus_code=switched_off_genus))

    nothing_written(before, mark)


def test_ac11_an_unknown_genus_is_refused(tech: User) -> None:
    with refused("list_item_unknown"):
        register_plant(tech, a_plant(genus_code="XYZ"))


# ------------------------------------------------------- the name (AC8, §9)
@pytest.mark.parametrize("name", ["", "   ", "sp. ???", "Pink?"])
def test_ac8_a_blank_name_or_one_with_a_question_mark_is_refused(
    tech: User, name: str
) -> None:
    before, mark = plant_count(), audit_mark()

    with refused("plant_name_valid"):
        register_plant(tech, a_plant(full_name=name))

    nothing_written(before, mark)


def test_a_name_over_200_characters_is_refused(tech: User) -> None:
    with refused("plant_name_too_long"):
        register_plant(tech, a_plant(full_name="a" * 201))


def test_a_name_of_200_characters_is_saved(tech: User) -> None:
    assert register_plant(tech, a_plant(full_name="a" * 200))[1] is True


@pytest.mark.parametrize("hidden", [ZERO_WIDTH_SPACE, "\u0007", " "])
def test_a_name_with_a_hidden_character_is_refused(tech: User, hidden: str) -> None:
    with refused("plant_name_chars"):
        register_plant(tech, a_plant(full_name=f"pink{hidden}princess"))


def test_f4_a_no_break_space_in_a_name_is_a_plain_space(tech: User) -> None:
    """Review F4: so `name_key` and the index see the same name."""
    existing = plant_made_by(tech, 30, full_name="Pink Princess")

    with pytest.raises(NameTaken) as caught:
        register_plant(tech, a_plant(full_name=f"pink{NO_BREAK_SPACE}princess"))

    assert caught.value.plant.pk == existing


def test_f4_a_no_break_space_is_stored_as_a_plain_space(tech: User) -> None:
    plant, _ = register_plant(tech, a_plant(full_name=f"sp.{NO_BREAK_SPACE}'Red Vein'"))

    assert Plant.objects.get(pk=plant.pk).full_name == "sp. 'Red Vein'"


# --------------------------------------------------- the genus word (AC8, §6.2)
@pytest.mark.parametrize(
    ("typed", "fixed"),
    [
        ("Philodendron erubescens 'Pink Princess'", "erubescens 'Pink Princess'"),
        ("philodendron gloriosum", "gloriosum"),
        ("'Philodendron' sp. 'Red Vein'", "sp. 'Red Vein'"),
        (f"Philodendron{NO_BREAK_SPACE}gloriosum", "gloriosum"),
    ],
)
def test_ac8_a_name_starting_with_its_genus_is_refused_with_the_fix(
    tech: User, typed: str, fixed: str
) -> None:
    before, mark = plant_count(), audit_mark()

    with pytest.raises(GenusWordRefused) as caught:
        register_plant(tech, a_plant(full_name=typed))

    assert (caught.value.rule, caught.value.fixed) == (
        "plant_name_starts_with_genus",
        fixed,
    )
    assert "The genus is shown in front of the name already." in caught.value.message
    nothing_written(before, mark)


def test_ac8_a_two_word_genus_needs_both_words(tech: User, two_word_genus: str) -> None:
    with pytest.raises(GenusWordRefused) as caught:
        register_plant(
            tech,
            a_plant(genus_code=two_word_genus, full_name="Dionaea Muscipula 'B52'"),
        )
    assert caught.value.fixed == "'B52'"

    _, created = register_plant(
        tech, a_plant(genus_code=two_word_genus, full_name="Dionaea 'B52'")
    )
    assert created


def test_ac8_the_genus_alone_is_refused_with_a_blank_fix(tech: User) -> None:
    with pytest.raises(GenusWordRefused) as caught:
        register_plant(tech, a_plant(genus_code="HYA", full_name="Hoya"))

    assert caught.value.fixed == ""
    assert "Type the name without the genus." in caught.value.message


def test_ac8_another_genus_word_is_not_this_rule(tech: User) -> None:
    """Only the chosen genus's word is refused: a Hoya named "Philodendron …"."""
    _, created = register_plant(
        tech, a_plant(genus_code="HYA", full_name="Philodendron Look-alike")
    )
    assert created


def test_ac8_the_admin_may_keep_the_genus_word(admin: User) -> None:
    typed = "Philodendron 'Philodendron Queen'"

    plant, created = register_plant(
        admin, a_plant(full_name=typed, keep_genus_word=True)
    )

    assert created
    assert Plant.objects.get(pk=plant.pk).full_name == typed


@pytest.mark.parametrize("person", ["supervisor", "tech"])
def test_f5_a_forged_keep_from_anyone_else_is_a_403(
    person: str, request: pytest.FixtureRequest
) -> None:
    who: User = request.getfixturevalue(person)
    before, mark = plant_count(), audit_mark()

    with not_allowed("role_not_allowed"):
        register_plant(
            who, a_plant(full_name="Philodendron gloriosum", keep_genus_word=True)
        )

    nothing_written(before, mark)


# ------------------------------------------------------------ held and source
def test_ac5_a_held_plant_needs_a_source(tech: User) -> None:
    before, mark = plant_count(), audit_mark()

    with refused("plant_source_required"):
        register_plant(tech, a_plant(held=True, source=None))

    nothing_written(before, mark)


@pytest.mark.parametrize("source", ["purchase", "gift", "propagated", "unknown"])
def test_each_source_may_be_saved_held_or_wanted(tech: User, source: str) -> None:
    held, _ = register_plant(tech, a_plant(full_name="held one", source=source))
    wanted, _ = register_plant(
        tech, a_plant(full_name="wanted one", held=False, source=source)
    )

    assert Plant.objects.get(pk=held.pk).source == source
    assert Plant.objects.get(pk=wanted.pk).status == PlantStatus.CANDIDATE


@pytest.mark.parametrize("field", ["source_note", "notes"])
def test_a_note_over_1000_characters_is_refused(tech: User, field: str) -> None:
    with refused("plant_note_too_long"):
        register_plant(tech, a_plant(**{field: "n" * 1001}))


@pytest.mark.parametrize("field", ["source_note", "notes"])
def test_a_note_with_a_hidden_character_is_refused(tech: User, field: str) -> None:
    with refused("plant_note_chars"):
        register_plant(tech, a_plant(**{field: f"seller{ZERO_WIDTH_SPACE}name"}))


def test_notes_are_trimmed(tech: User) -> None:
    plant, _ = register_plant(tech, a_plant(notes="  in the shade house  "))

    assert Plant.objects.get(pk=plant.pk).notes == "in the shade house"


# ------------------------------------------------------- same name (AC7, §6.1)
def test_ac7_the_same_name_in_the_genus_is_refused_naming_the_plant(
    tech: User, other_tech: User
) -> None:
    existing = plant_made_by(other_tech, 30, full_name="erubescens 'Pink Princess'")
    before, mark = plant_count(), audit_mark()

    with pytest.raises(NameTaken) as caught:
        register_plant(tech, a_plant(full_name="Erubescens  PINK PRINCESS"))

    assert caught.value.rule == "plant_name_unique_in_genus"
    assert caught.value.plant.pk == existing
    assert caught.value.message == (
        f"{plant_id(existing)} Philodendron erubescens 'Pink Princess'"
        " already has this name."
    )
    nothing_written(before, mark)


def test_f13_the_message_names_the_sku_when_the_plant_has_one(tech: User) -> None:
    existing = plant_made_by(tech, 30, full_name="gloriosum")
    give_sku(existing, "PHL005", tech.pk)

    with pytest.raises(NameTaken) as caught:
        register_plant(tech, a_plant(full_name="gloriosum"))

    assert caught.value.message.startswith("PHL005 Philodendron gloriosum")


def test_ac7_a_retired_plant_s_name_says_to_ask_the_admin(tech: User) -> None:
    plant_made_by(tech, 30, full_name="gloriosum", status="retired")

    with pytest.raises(NameTaken) as caught:
        register_plant(tech, a_plant(full_name="gloriosum"))

    assert caught.value.message.endswith(
        "already has this name. Ask the Admin to bring it back."
    )


def test_ac7_a_voided_plant_s_name_is_free_again(tech: User) -> None:
    plant_made_by(tech, 30, full_name="gloriosum", status="voided")

    assert register_plant(tech, a_plant(full_name="gloriosum"))[1] is True


def test_ac7_the_same_name_in_another_genus_is_saved(tech: User) -> None:
    plant_made_by(tech, 30, genus_code="HYA", full_name="gloriosum")

    assert register_plant(tech, a_plant(full_name="gloriosum"))[1] is True


def test_f13_the_message_never_holds_markup(tech: User) -> None:
    """The page makes the link, autoescaped; the message is plain text."""
    plant_made_by(tech, 30, full_name="<b>bold</b>")

    with pytest.raises(NameTaken) as caught:
        register_plant(tech, a_plant(full_name="<b>bold</b>"))

    assert "<a " not in caught.value.message


# ------------------------------------------- a second tap (Q4 a, AC9, F1, F12)
def test_q4_a_second_save_by_the_same_person_lands_on_the_plant(tech: User) -> None:
    first, _ = register_plant(tech, a_plant())
    before, mark = plant_count(), audit_mark()

    again, created = register_plant(tech, a_plant())

    assert (again.pk, created) == (first.pk, False)
    nothing_written(before, mark)


def test_f12_a_second_save_with_other_notes_is_refused(tech: User) -> None:
    first, _ = register_plant(tech, a_plant(notes="shade"))

    with pytest.raises(NameTaken) as caught:
        register_plant(tech, a_plant(notes="sun"))

    assert caught.value.plant.pk == first.pk


@pytest.mark.parametrize(
    "different",
    [{"held": False, "source": None}, {"source": "purchase"}, {"source_note": "x"}],
)
def test_f12_a_second_save_that_differs_in_any_of_the_four_is_refused(
    tech: User, different: dict[str, object]
) -> None:
    register_plant(tech, a_plant())

    with pytest.raises(NameTaken):
        register_plant(tech, a_plant(**different))


def test_q4_after_the_window_the_same_save_is_refused(tech: User) -> None:
    minutes = OUTSIDE_THE_WINDOW.total_seconds() / 60
    plant_made_by(tech, minutes, full_name="erubescens 'Pink Princess'")

    with pytest.raises(NameTaken):
        register_plant(tech, a_plant())


def test_q4_the_same_save_by_another_person_is_refused(
    tech: User, other_tech: User
) -> None:
    register_plant(other_tech, a_plant())

    with pytest.raises(NameTaken):
        register_plant(tech, a_plant())


# ------------------------------------------------------------- the words (§9)
@pytest.mark.parametrize(("rule", "words"), sorted(NEW_WORDS.items()))
def test_each_new_rule_has_the_designs_words(rule: str, words: str) -> None:
    assert MESSAGES.get(rule) == words


def test_the_hidden_note_rule_uses_the_hidden_character_words() -> None:
    assert MESSAGES.get("plant_note_chars") == MESSAGES.get("plant_name_chars")
