"""What each reference list allows (U0.9 design §3.1). No database.

The patterns are the database checks' regexes (`^…$`); Python checks them
with `re.fullmatch`, so a trailing newline can't pass (U0.8 G4 LOW).

`core.refusals` builds its messages from this module, so it imports nothing
from the apps: an import of `core` or a model here would be a cycle.
"""

from dataclasses import dataclass
from enum import StrEnum

MEDIA_CODE_PATTERN = r"^[A-Z][A-Z0-9]{2,9}$"  # M001, G002, R001
GENUS_CODE_PATTERN = r"^[A-Z]{3}$"  # PHL
CONTAINER_TYPE_PATTERN = r"^[a-z][a-z0-9_]{1,31}$"  # magenta_box
SALE_CHANNEL_PATTERN = CONTAINER_TYPE_PATTERN  # shopify; the same shape
LABEL_MAX_LENGTH = 100
SURROGATES = range(0xD800, 0xE000)


def storable(text: str) -> bool:
    """PostgreSQL text holds no NUL, and a lone surrogate has no UTF-8 (G4 M1)."""
    return "\x00" not in text and not any(ord(char) in SURROGATES for char in text)


class ListName(StrEnum):
    STAGES = "stages"
    MEDIA_CODES = "media_codes"
    LOCATIONS = "locations"
    GENERA = "genera"
    CONTAINER_TYPES = "container_types"
    SALE_CHANNELS = "sale_channels"
    ACTIONS = "actions"  # fixed (design §4)
    COUNT_UNITS = "count_units"  # fixed (design §4)


class Change(StrEnum):
    ADD = "add"
    LABEL = "label"
    SWITCH_OFF = "switch_off"
    SWITCH_ON = "switch_on"


@dataclass(frozen=True)
class ListRules:
    name: ListName
    allowed: frozenset[Change]
    refused_as: str  # the rule for a change not allowed
    code_pattern: str | None  # None: no codes added
    code_rules: tuple[str, ...]  # checked in order; genera has two
    order: str  # "sort_order", "code", "label" or "fixed"
    # A dropdown reads `code · label` where staff use the code (U0.10a Q2).
    shows_code: bool = False
    # U3.4a §4.3: a change checked by another matrix row, by its name (this
    # module imports nothing from the apps); a change not named here needs
    # `edit_reference_lists`. A tuple, so the rules stay hashable.
    changed_by: tuple[tuple[Change, str], ...] = ()


ALL_CHANGES = frozenset(Change)
SWITCHING = frozenset({Change.LABEL, Change.SWITCH_OFF, Change.SWITCH_ON})
LABEL_ONLY = frozenset({Change.LABEL})
NO_CHANGES: frozenset[Change] = frozenset()

LIST_RULES: dict[ListName, ListRules] = {
    rules.name: rules
    for rules in (
        ListRules(
            ListName.STAGES,
            SWITCHING,
            "stages_order_fixed",
            None,
            (),
            "sort_order",
            shows_code=True,
        ),
        ListRules(ListName.LOCATIONS, LABEL_ONLY, "locations_fixed", None, (), "code"),
        ListRules(
            ListName.MEDIA_CODES,
            ALL_CHANGES,
            "",
            MEDIA_CODE_PATTERN,
            ("media_codes_code_format",),
            "code",
            shows_code=True,
        ),
        ListRules(
            ListName.GENERA,
            ALL_CHANGES,
            "",
            GENUS_CODE_PATTERN,
            ("genera_code_format", "genera_code_not_id_prefix"),
            "code",
            shows_code=True,
        ),
        ListRules(
            ListName.CONTAINER_TYPES,
            ALL_CHANGES,
            "",
            CONTAINER_TYPE_PATTERN,
            ("container_types_code_format",),
            "label",
        ),
        ListRules(
            ListName.SALE_CHANNELS,
            ALL_CHANGES,
            "",
            SALE_CHANNEL_PATTERN,
            ("sale_channels_code_format",),
            "label",
        ),
        ListRules(ListName.ACTIONS, NO_CHANGES, "list_fixed", None, (), "fixed"),
        ListRules(ListName.COUNT_UNITS, NO_CHANGES, "list_fixed", None, (), "fixed"),
    )
}

# The tables the Admin edits. `reasons` isn't one (U0.9 spec Q7).
EDITABLE_TABLES = tuple(
    rules.name.value for rules in LIST_RULES.values() if rules.allowed
)
