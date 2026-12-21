"""U1.1 AC1–AC2, design §3 and §7: `search_plants`, on the real database.

pg_trgm's `word_similarity(text, name_key) >= 0.6` lists close matches after
the exact ones (contained in `name_key`). A leading genus name narrows the
search; an exact ID opens its plant, Voided and Retired included; a word
that is an ID lists a non-voided plant with the reason. Reviews F2–F4, F14.

Contracts G2 fixed: `search_plants(text) -> Results` with `opens`,
`former_sku`, `genus_code` and `hits` (`Hit(plant, reason, close)`).
"""

import pytest

from cucumber.core.tests.rows import give_sku, issue_sku, make_plant
from cucumber.ids.formats import batch_id, plant_id
from cucumber.plants.models import PlantStatus
from cucumber.plants.search import (
    CLOSE_MATCH,
    LONGEST_SEARCH,
    MOST_CLOSE_MATCHES,
    Results,
    search_plants,
)
from cucumber.plants.tests.conftest import plant_in

pytestmark = pytest.mark.django_db

NO_BREAK_SPACE = " "


def names(results: Results, close: bool | None = None) -> list[str]:
    return [
        hit.plant.full_name
        for hit in results.hits
        if close is None or hit.close is close
    ]


def reason_for(results: Results, plant: int) -> str:
    return next(hit.reason for hit in results.hits if hit.plant.pk == plant)


def test_the_cutoff_is_the_measured_one() -> None:
    assert (CLOSE_MATCH, MOST_CLOSE_MATCHES, LONGEST_SEARCH) == (0.6, 20, 200)


# --------------------------------------------- §7's V.2 typos (AC1b, Q4)
@pytest.mark.parametrize(
    ("typed", "meant"),
    [
        ("pink princes", "Pink Princess"),
        ("pnk princess", "Pink Princess"),
        ("stingrey", "Stingray"),
        ("dragonscale", "Dragon Scale"),
        ("jose buena", "Jose Bueno"),
        ("carnosa snow ball", "carnosa Snowball"),
        ("burmannii humpty doo", "burmanii Humpty Doo"),
        ("thai constelation", "deliciosa Thai Constellation variegated"),
    ],
)
def test_ac1b_each_v2_typo_finds_its_plant(
    v2_plants: dict[str, int], typed: str, meant: str
) -> None:
    assert meant in names(search_plants(typed))


def test_ac1b_a_close_match_is_marked_and_comes_after_the_exact_ones(
    v2_plants: dict[str, int],
) -> None:
    results = search_plants("stingrey")

    assert names(results, close=True) == ["Stingray"]
    assert names(results, close=False) == []


def test_ac4_a_plant_we_don_t_hold_finds_nothing(v2_plants: dict[str, int]) -> None:
    assert search_plants("kerrii").hits == []


# ---------------------------------------------------- exact matches (AC1, AC1a)
def test_ac1_a_word_in_the_name_finds_it_exactly(v2_plants: dict[str, int]) -> None:
    assert names(search_plants("snowball"), close=False) == ["carnosa Snowball"]


@pytest.mark.parametrize("typed", ["white knight", "pink princess"])
def test_ac1a_a_cross_is_found_from_either_parent(
    v2_plants: dict[str, int], typed: str
) -> None:
    assert "'Pink Princess' x 'White Knight'" in names(
        search_plants(typed), close=False
    )


def test_ac1a_the_cross_is_listed_next_to_the_parent(v2_plants: dict[str, int]) -> None:
    exact = names(search_plants("pink princess"), close=False)

    assert exact[:2] == ["Pink Princess", "'Pink Princess' x 'White Knight'"]


@pytest.mark.parametrize(
    "typed",
    [
        "'PINK'   princess",
        "  pink princess  ",
        "“Pink” ‘Princess’",
        f"pink{NO_BREAK_SPACE}princess",
    ],
)
def test_ac1_case_quote_marks_and_spaces_are_ignored_as_name_key_does(
    v2_plants: dict[str, int], typed: str
) -> None:
    assert "Pink Princess" in names(search_plants(typed), close=False)


def test_ac1_retired_plants_are_listed_voided_ones_are_not(user: int) -> None:
    retired = make_plant(user, full_name="Glorious", status="retired")
    make_plant(user, full_name="Glorious", status="voided")

    results = search_plants("glorious")

    assert [hit.plant.pk for hit in results.hits] == [retired]
    assert results.hits[0].plant.status == "retired"


def test_exact_matches_are_by_genus_name_then_name(user: int) -> None:
    for genus, name in [
        ("PHL", "Velvet b"),
        ("HYA", "Velvet"),
        ("ALC", "Velvet"),
        ("PHL", "Velvet a"),
    ]:
        make_plant(user, genus_code=genus, full_name=name)

    hits = search_plants("velvet").hits

    assert [(hit.plant.genus_id, hit.plant.full_name) for hit in hits] == [
        ("ALC", "Velvet"),
        ("HYA", "Velvet"),
        ("PHL", "Velvet a"),
        ("PHL", "Velvet b"),
    ]


def test_at_most_twenty_close_matches_after_the_exact_one(user: int) -> None:
    make_plant(user, full_name="Pink Princess")
    for number in range(25):
        make_plant(user, full_name=f"pink princes {number:02}")

    results = search_plants("pink princess")

    assert names(results, close=False) == ["Pink Princess"]
    assert len(names(results, close=True)) == MOST_CLOSE_MATCHES
    assert [hit.close for hit in results.hits] == [False] + [True] * MOST_CLOSE_MATCHES


# ------------------------------------------------------- a genus in front (AC1)
def test_ac1_a_genus_name_in_front_narrows_to_that_genus(
    v2_plants: dict[str, int],
) -> None:
    results = search_plants("philodendron pink")

    assert results.genus_code == "PHL"
    assert {hit.plant.genus_id for hit in results.hits} == {"PHL"}
    assert "Pink Princess" in names(results)
    assert "Pink Silver" not in names(results)


def test_ac1_a_genus_alone_lists_that_genus(v2_plants: dict[str, int]) -> None:
    results = search_plants("Hoya")

    assert results.genus_code == "HYA"
    assert sorted(names(results)) == [
        "Pink Silver",
        "burmanii Humpty Doo",
        "carnosa Snowball",
    ]


def test_ac1_a_two_word_genus_narrows_with_both_words(
    user: int, two_word_genus: str
) -> None:
    make_plant(user, genus_code=two_word_genus, full_name="Red Dragon")
    make_plant(user, full_name="Red Emerald")

    results = search_plants("dionaea  MUSCIPULA red")

    assert results.genus_code == two_word_genus
    assert names(results) == ["Red Dragon"]


def test_ac1_a_switched_off_genus_still_narrows(
    user: int, switched_off_genus: str
) -> None:
    """§3 step 3: an active or inactive genus's name."""
    results = search_plants("anthurium")

    assert results.genus_code == switched_off_genus


# ---------------------------------------------------------- exact IDs (AC2)
def test_ac2_a_plt_number_opens_the_plant(v2_plants: dict[str, int]) -> None:
    plant = v2_plants["Jose Bueno"]

    results = search_plants(plant_id(plant))

    assert results.opens is not None and results.opens.pk == plant
    assert results.former_sku is None


@pytest.mark.parametrize("status", ["voided", "retired"])
def test_ac2_an_id_opens_a_voided_or_retired_plant(user: int, status: str) -> None:
    plant = make_plant(user, full_name="Gone", status=status)

    opened = search_plants(plant_id(plant)).opens

    assert opened is not None and opened.pk == plant


def test_ac2_an_sku_opens_its_plant(user: int) -> None:
    plant = make_plant(user, full_name="gloriosum")
    give_sku(plant, "PHL005", user)

    opened = search_plants("phl005").opens

    assert opened is not None and opened.pk == plant


def test_ac2_a_former_sku_opens_the_plant_and_says_so(user: int) -> None:
    plant = make_plant(user, full_name="gloriosum")
    issue_sku(plant, "PHL005", user)  # issued, then replaced: a former SKU
    give_sku(plant, "PHL006", user)

    results = search_plants("PHL005")

    assert results.opens is not None and results.opens.pk == plant
    assert results.former_sku == "PHL005"


def test_a_batch_name_doesnt_open_anything(batch: int) -> None:
    """Spec out of scope: batches open from the search box in U1.3."""
    results = search_plants(batch_id(batch))

    assert results.opens is None


# --------------------------------------------- IDs among words (§3 step 4)
def test_ac1b_a_former_sku_among_words_gives_the_reason_line(
    v2_plants: dict[str, int], user: int
) -> None:
    plant = v2_plants["gloriosum"]
    issue_sku(plant, "PHL005", user)  # issued, then replaced: a former SKU
    give_sku(plant, "PHL006", user)

    results = search_plants("PHL005 pink")

    assert results.opens is None
    assert reason_for(results, plant) == "Matched former SKU PHL005"
    assert "Pink Princess" in names(results)


def test_ac1b_a_plt_number_among_words_gives_the_reason_line(
    v2_plants: dict[str, int],
) -> None:
    plant = v2_plants["Black Cardinal"]

    results = search_plants(f"{plant_id(plant)} pink")

    assert reason_for(results, plant) == f"Matched {plant_id(plant)}"


def test_f3_a_plt_number_typed_with_a_space_is_found(v2_plants: dict[str, int]) -> None:
    plant = v2_plants["Black Cardinal"]
    spaced = plant_id(plant).replace("-", " ")

    results = search_plants(f"{spaced} pink")

    assert reason_for(results, plant) == f"Matched {plant_id(plant)}"


def test_f3_only_the_first_three_words_are_tried_as_ids(
    v2_plants: dict[str, int],
) -> None:
    plant = v2_plants["Black Cardinal"]

    results = search_plants(f"pink white knight {plant_id(plant)}")

    assert plant not in [hit.plant.pk for hit in results.hits]


def test_f2_a_voided_plant_is_not_listed_from_a_word(user: int) -> None:
    voided = make_plant(user, full_name="Gone", status="voided")

    results = search_plants(f"{plant_id(voided)} gone")

    assert voided not in [hit.plant.pk for hit in results.hits]


def test_f3_a_batch_name_among_words_is_dropped(user: int, batch: int) -> None:
    """`batch` belongs to the `plant` fixture's Pink Princess."""
    make_plant(user, genus_code="ALC", full_name="Stingray")

    results = search_plants(f"{batch_id(batch)} stingray")

    assert results.opens is None
    assert names(results, close=False) == ["Stingray"]


def test_f14_part_of_an_sku_or_of_a_code_finds_nothing(user: int) -> None:
    plant = make_plant(user, full_name="gloriosum")
    give_sku(plant, "PHL005", user)

    for typed in ("PHL00", "PH", "AL"):
        results = search_plants(typed)
        assert results.opens is None
        assert results.hits == [], typed


# ------------------------------------------------- partial genus (I-1)
@pytest.mark.parametrize("typed", ["ALC", "alc", "alo", "ALOC", "Alocasia"])
def test_i1_a_code_or_the_first_letters_of_a_name_list_the_genus(
    v2_plants: dict[str, int], user: int, typed: str
) -> None:
    make_plant(user, genus_code="PHL", full_name="alocasia alc")

    results = search_plants(typed)

    assert results.genus_code == "ALC"
    assert names(results)[:2] == ["Dragon Scale", "Stingray"]
    assert "alocasia alc" in names(results)  # a name that matches too


def test_i1_followed_by_words_it_narrows_to_the_genus(
    v2_plants: dict[str, int],
) -> None:
    results = search_plants("ALC stingray")

    assert names(results, close=False) == ["Stingray"]
    assert results.genus_code == "ALC"


def test_i1_nothing_in_the_genus_searches_the_whole_text_as_a_name(
    v2_plants: dict[str, int], user: int
) -> None:
    make_plant(user, genus_code="HYA", full_name="alo snowball")

    results = search_plants("alo snowball")

    assert names(results, close=False) == ["alo snowball"]


# ------------------------------------------------------- the text (F3, F4)
def test_f3_the_text_is_cut_at_200_characters(v2_plants: dict[str, int]) -> None:
    """Spaces past 200 are cut with the rest, so only "pink princess" is left."""
    typed = "pink princess" + " " * (LONGEST_SEARCH - 13) + "zzz"

    assert "Pink Princess" in names(search_plants(typed), close=False)


def test_a_blank_text_is_the_list_not_a_search(v2_plants: dict[str, int]) -> None:
    results = search_plants("   ")

    assert results.opens is None and results.genus_code is None
    assert len(results.hits) == len(v2_plants)


@pytest.mark.parametrize("typed", ["a\x00b", "\x00", "pink\x07 princess"])
def test_a_control_character_in_the_text_is_dropped_not_a_crash(
    typed: str, v2_plants: dict[str, int]
) -> None:
    results = search_plants(typed)

    assert results.opens is None


# ------------------------------------------------- seller in the note (I-4)
def seller_plant(user: int, note: str, status: str = "collection", **kw: object) -> int:
    values: dict[str, object] = {"full_name": "gloriosum", "source": "purchase"}
    return plant_in(status, user, None, **{**values, "source_note": note, **kw})


@pytest.mark.parametrize("typed", ["green leaf", "GREEN LEAF", "  green   leaf  "])
def test_i4_a_seller_in_the_note_is_found_and_marked(user: int, typed: str) -> None:
    plant = seller_plant(user, "Bought from Green  Leaf Nursery, Chiang Mai")

    results = search_plants(typed)

    assert reason_for(results, plant) == "Matched seller"


def test_i4_a_seller_that_starts_like_a_genus_is_still_found(user: int) -> None:
    plant = seller_plant(user, "Alo Garden", genus_code="PHL")

    for typed in ("alo garden", "Alo"):
        assert reason_for(search_plants(typed), plant) == "Matched seller"


def test_i4_a_plant_named_like_the_text_is_not_marked_seller(user: int) -> None:
    plant = seller_plant(user, "gloriosum shop")

    assert reason_for(search_plants("gloriosum"), plant) == ""


def test_i4_the_status_narrows_seller_matches_and_voided_never_shows(
    user: int,
) -> None:
    kept = seller_plant(user, "Green Leaf", status="portfolio", full_name="portfolio")
    seller_plant(user, "Green Leaf", status="collection", full_name="collection")
    seller_plant(user, "Green Leaf", status="voided", full_name="voided")

    picked = search_plants("green leaf", PlantStatus.PORTFOLIO)

    assert [hit.plant.pk for hit in picked.hits] == [kept]
    assert len(search_plants("green leaf").hits) == 2


# ------------------------------------------------ typing never opens (I-4)
def test_i4_while_typing_an_id_lists_its_plant_instead_of_opening_it(
    user: int,
) -> None:
    plant = make_plant(user, full_name="gloriosum")

    results = search_plants(plant_id(plant), may_open=False)

    assert results.opens is None
    assert reason_for(results, plant) == f"Matched {plant_id(plant)}"
