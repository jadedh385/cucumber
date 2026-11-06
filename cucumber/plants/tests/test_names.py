"""U1.1 AC8, design §6.2: the genus-word rule's one place, `genus_word_fix`.

"Starts with" is the first n words of the name, keyed as `name_key` keys
them (case, quote marks, extra spaces), equal to the genus name's n words.
No database: the rule is plain text.
"""

import pytest

from cucumber.plants.names import genus_word_fix

PHILODENDRON = "Philodendron"
DIONAEA = "Dionaea Muscipula"  # two words: both are needed


@pytest.mark.parametrize(
    ("genus", "typed", "fixed"),
    [
        (
            PHILODENDRON,
            "Philodendron erubescens 'Pink Princess'",
            "erubescens 'Pink Princess'",
        ),
        (PHILODENDRON, "philodendron erubescens", "erubescens"),
        (PHILODENDRON, "'Philodendron' sp. 'Red Vein'", "sp. 'Red Vein'"),
        (PHILODENDRON, "“Philodendron” gloriosum", "gloriosum"),
        (PHILODENDRON, "  PHILODENDRON   gloriosum ", "gloriosum"),
        (DIONAEA, "Dionaea Muscipula 'Red Dragon'", "'Red Dragon'"),
        (DIONAEA, "dionaea   muscipula 'B52'", "'B52'"),
    ],
)
def test_ac8_a_name_starting_with_its_genus_gets_the_genus_taken_off(
    genus: str, typed: str, fixed: str
) -> None:
    assert genus_word_fix(genus, typed) == fixed


@pytest.mark.parametrize(
    ("genus", "typed"),
    [
        (PHILODENDRON, "erubescens 'Pink Princess'"),
        (PHILODENDRON, "Philodendrons gloriosum"),  # a longer word isn't the genus
        (PHILODENDRON, "gloriosum Philodendron"),  # not in front
        (PHILODENDRON, "'Pink Princess' x 'White Knight'"),
        (DIONAEA, "Dionaea 'Red Dragon'"),  # half of a two-word genus
        (DIONAEA, "Muscipula 'Red Dragon'"),
    ],
)
def test_ac8_a_name_not_starting_with_its_genus_has_no_fix(
    genus: str, typed: str
) -> None:
    assert genus_word_fix(genus, typed) is None


@pytest.mark.parametrize("typed", ["Philodendron", " 'philodendron' "])
def test_ac8_the_genus_alone_has_a_blank_fix(typed: str) -> None:
    """Design §6.2: no "Save as" button then; the message says to type the name."""
    assert genus_word_fix(PHILODENDRON, typed) == ""


def test_ac8_the_fix_keeps_the_rest_of_the_name_as_typed() -> None:
    """Case and quote marks after the genus are the person's (§6.2 step 3)."""
    assert genus_word_fix(PHILODENDRON, "PHILODENDRON Erubescens 'PINK'") == (
        "Erubescens 'PINK'"
    )
