"""The character rule for a label (U0.10b AC33, design §6). No database.

Migration `0009` holds its own copy as a PostgreSQL class (`HIDDEN_CLASS`),
so a past migration never changes with this file.
"""

import unicodedata

from cucumber.core.refusals import refuse
from cucumber.references.lists import storable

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


def checked_text(
    text: str, *, max_length: int, too_long: str, hidden: str, newlines: bool = False
) -> str:
    """Free text as stored: NFC, trimmed, at most `max_length` characters, and no
    hidden or control character (U3.4a §4.1). A newline is kept only when
    `newlines` is set. Refused by rule name, with nothing written."""
    cleaned = unicodedata.normalize("NFC", text).strip()
    if len(cleaned) > max_length:
        raise refuse(too_long)
    kept = cleaned.replace("\n", "") if newlines else cleaned
    if not storable(kept) or has_hidden_character(kept):
        raise refuse(hidden)
    return cleaned
