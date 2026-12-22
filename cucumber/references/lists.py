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
# A media component or unit's key is made from its name (U3.4a F7): a prefix,
# then at most 12 letters or digits of the name, then a 10-character hash.
MEDIA_KEY_PATTERN = CONTAINER_TYPE_PATTERN
LABEL_MAX_LENGTH = 100
SUBCULTURE_DAYS_MAX = 365  # U2.2 Q2 a: catches 2100 for 21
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
    MEDIA_COMPONENTS = "media_components"  # U3.4a
    MEDIA_UNITS = "media_units"  # U3.4a
    ACTIONS = "actions"  # fixed (design §4)
    COUNT_UNITS = "count_units"  # fixed (design §4)


class Change(StrEnum):
    ADD = "add"
    LABEL = "label"
    SWITCH_OFF = "switch_off"
    SWITCH_ON = "switch_on"
    SUBCULTURE_DAYS = "subculture_days"  # U2.2: stages only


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
    # U3.4a F7: a new item's key is made from its label, not typed, so the
    # list page shows the label only (the key is never seen).
    key_made: bool = False


ALL_CHANGES = frozenset(Change) - {Change.SUBCULTURE_DAYS}
SWITCHING = frozenset({Change.LABEL, Change.SWITCH_OFF, Change.SWITCH_ON})
LABEL_ONLY = frozenset({Change.LABEL})
NO_CHANGES: frozenset[Change] = frozenset()
# U3.4a §4.3: a worker adds to the media lists; every other change is the Admin's.
MEDIA_ADD: tuple[tuple[Change, str], ...] = ((Change.ADD, "edit_media"),)
# U3.4a F7: a made key is `prefix` + up to 12 letters or digits of the name +
# `_` + 10 hex characters of its hash.
MEDIA_KEY_PREFIX = {"media_components": "cmp_", "media_units": "unit_"}
MEDIA_KEY_LETTERS = 12
MEDIA_KEY_HASH = 10

LIST_RULES: dict[ListName, ListRules] = {
    rules.name: rules
    for rules in (
        ListRules(
            ListName.STAGES,
            SWITCHING | {Change.SUBCULTURE_DAYS},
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
            changed_by=MEDIA_ADD,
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
        ListRules(
            ListName.MEDIA_COMPONENTS,
            ALL_CHANGES,
            "",
            MEDIA_KEY_PATTERN,
            ("media_components_code_format",),
            "label",
            changed_by=MEDIA_ADD,
            key_made=True,
        ),
        ListRules(
            ListName.MEDIA_UNITS,
            ALL_CHANGES,
            "",
            MEDIA_KEY_PATTERN,
            ("media_units_code_format",),
            "label",
            changed_by=MEDIA_ADD,
            key_made=True,
        ),
        ListRules(ListName.ACTIONS, NO_CHANGES, "list_fixed", None, (), "fixed"),
        ListRules(ListName.COUNT_UNITS, NO_CHANGES, "list_fixed", None, (), "fixed"),
    )
}

# The tables the Admin edits. `reasons` isn't one (U0.9 spec Q7).
EDITABLE_TABLES = tuple(
    rules.name.value for rules in LIST_RULES.values() if rules.allowed
)
