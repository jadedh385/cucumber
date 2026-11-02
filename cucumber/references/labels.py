"""The character rule for a label (U0.10b AC33, design §6). No database.

Migration `0009` holds its own copy as a PostgreSQL class (`HIDDEN_CLASS`),
so a past migration never changes with this file.
"""

import unicodedata

# Control, format (zero-width, direction marks), line and paragraph separators.
HIDDEN_CATEGORIES = frozenset({"Cc", "Cf", "Zl", "Zp"})


def has_hidden_character(text: str) -> bool:
    """True when `text` holds a character nobody sees or that steers the text."""
    return any(unicodedata.category(char) in HIDDEN_CATEGORIES for char in text)
