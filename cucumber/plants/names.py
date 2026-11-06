"""The genus-word rule's one place (U1.1 design §6.2, AC8)."""

import re

# `name_key`'s quote marks (plants/models.py NAME_KEY), folded the same way here.
QUOTE_MARKS = re.compile("['\"\u2018\u2019\u201c\u201d]")


def _words(text: str) -> list[str]:
    return QUOTE_MARKS.sub("", text).lower().split()


def genus_word_fix(genus_name: str, typed: str) -> str | None:
    """`typed` without the genus name in front, or `None` when it doesn't start
    with it. Words are compared as `name_key` keys them (case, quote marks and
    extra spaces ignored); a two-word genus needs both words."""
    genus_words = _words(genus_name)
    typed_words = typed.split()
    if len(typed_words) < len(genus_words):
        return None
    front = " ".join(typed_words[: len(genus_words)])
    if _words(front) != genus_words:
        return None
    return " ".join(typed_words[len(genus_words) :])
