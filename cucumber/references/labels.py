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


# NFC shortens a text by a few times at most, so one this many times over the
# limit can't fit, and normalising it first costs quadratic time.
RAW_LENGTH_FACTOR = 10


def far_too_long(text: str, max_length: int) -> bool:
    """True when `text` as typed can be refused without normalising it."""
    return len(text) > RAW_LENGTH_FACTOR * max_length


def checked_text(
    text: str, *, max_length: int, too_long: str, hidden: str, newlines: bool = False
) -> str:
    """Free text as stored: NFC, trimmed, at most `max_length` characters, and no
    hidden or control character (U3.4a §4.1). A newline is kept only when
    `newlines` is set, and a browser's CRLF is stored as one. Refused by rule
    name, with nothing written."""
    if far_too_long(text, max_length):
        raise refuse(too_long)
    if newlines:
        text = text.replace("\r\n", "\n")
    cleaned = unicodedata.normalize("NFC", text).strip()
    if len(cleaned) > max_length:
        raise refuse(too_long)
    kept = cleaned.replace("\n", "") if newlines else cleaned
    if not storable(kept) or has_hidden_character(kept):
        raise refuse(hidden)
    return cleaned
