"""The genus-word rule's one place (U1.1 design §6.2, AC8)."""


def genus_word_fix(genus_name: str, typed: str) -> str | None:
    """`typed` without the genus name in front, or `None` when it doesn't start
    with it. Words are compared as `name_key` keys them (case, quote marks and
    extra spaces ignored); a two-word genus needs both words."""
    raise NotImplementedError("U1.1 G3")
