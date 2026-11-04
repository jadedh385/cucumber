"""The character rule for a label (U0.10b AC33, design §6). No database.

Migration `0009` holds its own copy as a PostgreSQL class (`HIDDEN_CLASS`),
so a past migration never changes with this file.
"""

import unicodedata

# Control, format (zero-width, direction marks), line and paragraph separators.
HIDDEN_CATEGORIES = frozenset({"Cc", "Cf", "Zl", "Zp"})


# Not in those categories, yet drawn as nothing: the combining grapheme joiner,
# Hangul fillers, Khmer inherent vowels, the braille blank (design G4b-2).
BLANK_CHARACTERS = frozenset(
    chr(point)
    for point in (0x034F, 0x115F, 0x1160, 0x17B4, 0x17B5, 0x2800, 0x3164, 0xFFA0)
)


def has_hidden_character(text: str) -> bool:
    """True when `text` holds a character nobody sees or that steers the text."""
    return any(
        char in BLANK_CHARACTERS or unicodedata.category(char) in HIDDEN_CATEGORIES
        for char in text
    )
