"""U1.1 AC6, design §7 (G0 gate focus, fuzzy): `likely_duplicates`.

The better of `word_similarity` both ways, `>= 0.6`, so a longer or shorter
new name is still flagged. Any genus, the same genus first, then by score;
Retired included, Voided left out; at most 10.

Contract G2 fixed: `likely_duplicates(genus_code, name) -> list[Plant]`.
"""

import pytest

from cucumber.core.tests.rows import make_plant
from cucumber.plants.search import MOST_DUPLICATES, likely_duplicates

pytestmark = pytest.mark.django_db


def found(genus_code: str, name: str) -> list[str]:
    return [plant.full_name for plant in likely_duplicates(genus_code, name)]


@pytest.mark.parametrize(
    ("genus", "new", "existing"),
    [
        ("PHL", "pink princes", "Pink Princess"),
        ("PHL", "pnk princess", "Pink Princess"),
        ("ALC", "stingrey", "Stingray"),
        ("ALC", "dragonscale", "Dragon Scale"),
        ("PHL", "jose buena", "Jose Bueno"),
        ("HYA", "carnosa snow ball", "carnosa Snowball"),
        ("HYA", "burmannii humpty doo", "burmanii Humpty Doo"),
        ("MON", "thai constelation", "deliciosa Thai Constellation variegated"),
        # longer and shorter than the stored name (§7)
        ("PHL", "pink princess variegated", "Pink Princess"),
        (
            "MON",
            "deliciosa thai constellation",
            "deliciosa Thai Constellation variegated",
        ),
    ],
)
def test_ac6_each_true_duplicate_is_flagged(
    v2_plants: dict[str, int], genus: str, new: str, existing: str
) -> None:
    assert existing in found(genus, new)


def test_ac6_a_new_cultivar_flags_nothing(v2_plants: dict[str, int]) -> None:
    assert found("HYA", "kerrii") == []


def test_ac6_unrelated_names_stay_out(v2_plants: dict[str, int]) -> None:
    """§7: nothing unrelated scored >= 0.6 on the V.2 names."""
    assert "Stingray" not in found("PHL", "pink princes")
    assert "gloriosum" not in found("PHL", "pink princes")


def test_ac6_any_genus_is_searched(v2_plants: dict[str, int]) -> None:
    assert "Pink Princess" in found("HYA", "pink princess")


def test_ac6_the_same_genus_comes_first(user: int) -> None:
    make_plant(user, genus_code="PHL", full_name="Pink Princess")
    make_plant(user, genus_code="HYA", full_name="Pink Princes")

    plants = likely_duplicates("HYA", "pink princess")

    assert [plant.genus_id for plant in plants] == ["HYA", "PHL"]


def test_ac6_retired_is_shown_voided_is_not(user: int) -> None:
    make_plant(user, full_name="Pink Princess", status="retired")
    make_plant(user, full_name="Pink Princess", status="voided")

    plants = likely_duplicates("PHL", "pink princes")

    assert [(plant.full_name, plant.status) for plant in plants] == [
        ("Pink Princess", "retired")
    ]


def test_ac6_at_most_ten_are_shown(user: int) -> None:
    for number in range(MOST_DUPLICATES + 2):
        make_plant(user, full_name=f"Pink Princess {number:02}")

    assert len(likely_duplicates("PHL", "pink princess")) == MOST_DUPLICATES == 10


def test_ac6_the_exact_name_is_a_duplicate_too(user: int) -> None:
    """The register page shows it in the panel before the service refuses it."""
    make_plant(user, full_name="Pink Princess")

    assert found("PHL", "'pink'  PRINCESS") == ["Pink Princess"]
