"""U0.10b AC33, design §6, §12: the stricter label rules in the service.

A label is normalised to NFC, trimmed, then refused if it holds a hidden or
control character (Cc, Cf, Zl, Zp) inside, then checked for blank and length
on the stored form. A label is unique in its list in any letter case.

Contracts the G3 build follows: `labels.has_hidden_character(text)`;
`services.check_label_free(name, code, label)` replaces `check_name_free`
and refuses `<table>_label_unique` (genera: `genera_name_unique`); a hidden
character is refused as `<table>_label_chars`; migration `0009` holds the
PostgreSQL class as `HIDDEN_CLASS`. Before G3 these fail on the import.
"""

import importlib
import threading
import time
import unicodedata
from collections.abc import Callable

import pytest
from django.contrib.auth.models import User
from django.db import connection

from cucumber.core.refusals import MESSAGES, Refused
from cucumber.core.tests.rows import AppConnection
from cucumber.references import services
from cucumber.references.lists import LABEL_MAX_LENGTH, ListName
from cucumber.references.reading import all_items, item
from cucumber.references.services import add_item, edit_label
from cucumber.references.tests.support import (
    ADDABLE,
    LABEL_RULE,
    SEEDED,
    nothing_written,
)

M, G, C = ListName.MEDIA_CODES, ListName.GENERA, ListName.CONTAINER_TYPES
S = ListName.SALE_CHANNELS
MC = ListName.MEDIA_COMPONENTS  # U3.4a
MU = ListName.MEDIA_UNITS  # U3.4a
EDITABLE = list(SEEDED)
HIDDEN_CATEGORIES = {"Cc", "Cf", "Zl", "Zp"}
# Drawn as nothing though not in those categories (G4b-2).
BLANK_POINTS = {0x034F, 0x115F, 0x1160, 0x17B4, 0x17B5, 0x2800, 0x3164, 0xFFA0}


def is_hidden(point: int) -> bool:
    return (
        point in BLANK_POINTS or unicodedata.category(chr(point)) in HIDDEN_CATEGORIES
    )


CHARS_MESSAGE = "This label has a hidden or control character. Remove it and try again."
UNIQUE_MESSAGE = "Another item in this list already has this label."
QA = "क़"  # NFC turns it into two characters (a composition exclusion)


def chars_rule(name: ListName) -> str:
    return f"{name.value}_label_chars"


def unique_rule(name: ListName) -> str:
    return "genera_name_unique" if name is G else f"{name.value}_label_unique"


def refusal_of(call: Callable[[], object]) -> Refused:
    with pytest.raises(Refused) as caught:
        call()
    return caught.value


# ---------------------------------------------------------- the characters
HIDDEN_INSIDE = {
    "zero-width space": "Agar\u200bmix",
    "right-to-left mark": "Agar\u200fmix",
    "tab": "Agar\tmix",
    "line separator": "Agar\u2028mix",
    "paragraph separator": "Agar\u2029mix",
    "escape": "Agar\x1bmix",
    "delete": "Agar\x7fmix",
    "soft hyphen": "Agar\xadmix",
    "byte order mark at the start": "\ufeffAgar",  # strip() keeps it
    "zero-width space at the end": "Agar\u200b",  # strip() keeps it
    "tag character": "Agar\U000e0041mix",
    "Hangul filler": "Agar\u3164mix",
    "braille blank": "Agar\u2800mix",
    "combining grapheme joiner": "Agar\u034fmix",
    "Khmer inherent vowel": "Agar\u17b4mix",
    "halfwidth Hangul filler alone": "\uffa0",
}


@pytest.mark.django_db
@pytest.mark.parametrize("name", EDITABLE, ids=str)
@pytest.mark.parametrize("label", HIDDEN_INSIDE.values(), ids=HIDDEN_INSIDE.keys())
def test_a_hidden_or_control_character_is_refused_by_its_rule(
    admin: User, name: ListName, label: str
) -> None:
    with nothing_written(name):
        refused = refusal_of(lambda: edit_label(admin, name, SEEDED[name], label))

    assert refused.rule == chars_rule(name)
    assert refused.message == CHARS_MESSAGE


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("typed", "saved"),
    [
        ("\u2028Agar mix\u2029", "Agar mix"),  # strip() takes these at the ends
        ("\tAgar mix\n", "Agar mix"),
        ("Agar mix", "Agar mix"),  # a space stays allowed
        ("Agar\xa0mix", "Agar\xa0mix"),  # so does a no-break space (Zs)
        ("Café", "Caf\xe9"),  # decomposed é is stored composed
    ],
    ids=["separators at the ends", "tab at the ends", "space", "nbsp", "nfc"],
)
def test_a_label_is_normalised_then_trimmed_then_saved(
    admin: User, typed: str, saved: str
) -> None:
    assert edit_label(admin, M, "M001", typed).label == saved
    assert item(M, "M001").label == saved  # type: ignore[union-attr]


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("typed", "accepted"),
    [
        ("x" * (LABEL_MAX_LENGTH - 2) + "é", True),  # 100 typed, 99 stored
        ("x" * (LABEL_MAX_LENGTH - 1) + "é", True),  # 101 typed, 100 stored
        ("x" * (LABEL_MAX_LENGTH - 1) + QA, False),  # 100 typed, 101 stored
    ],
    ids=["99 after nfc", "100 after nfc", "101 after nfc"],
)
def test_the_length_counts_the_stored_form(
    admin: User, typed: str, accepted: bool
) -> None:
    if accepted:
        assert len(edit_label(admin, M, "M001", typed).label) <= LABEL_MAX_LENGTH
        return
    with nothing_written(M):
        refused = refusal_of(lambda: edit_label(admin, M, "M001", typed))
    assert refused.rule == LABEL_RULE[M]


def test_has_hidden_character_follows_the_four_categories() -> None:
    labels = importlib.import_module("cucumber.references.labels")
    wrong = [
        hex(point)
        for point in range(1, 0x110000)
        if not 0xD800 <= point <= 0xDFFF
        and labels.has_hidden_character(chr(point)) != is_hidden(point)
    ]

    assert wrong == []


# ------------------------------------------------- unique in its list (Q3 a)
@pytest.mark.django_db
@pytest.mark.parametrize(("name", "code"), ADDABLE.items(), ids=str)
@pytest.mark.parametrize("again", ["Glass jar", "GLASS JAR", "glass jar "])
def test_an_add_with_a_label_already_in_the_list_is_refused(
    admin: User, name: ListName, code: str, again: str
) -> None:
    add_item(admin, name, code, "Glass Jar")
    other = {
        M: "M778",
        G: "XYW",
        C: "jiffy_pot_2",
        S: "market_stall_2",
        MC: "cmp_other",
        MU: "unit_other",
    }[name]

    with nothing_written(name):
        refused = refusal_of(lambda: add_item(admin, name, other, again))

    assert refused.rule == unique_rule(name)
    assert refused.message == MESSAGES[unique_rule(name)]


@pytest.mark.django_db
@pytest.mark.parametrize("name", EDITABLE, ids=str)
def test_a_relabel_to_another_items_label_in_any_case_is_refused(
    admin: User, name: ListName
) -> None:
    first, second = sorted(all_items(name))[:2]
    edit_label(admin, name, first, "Shared label")

    with nothing_written(name):
        refused = refusal_of(lambda: edit_label(admin, name, second, "SHARED label"))

    assert refused.rule == unique_rule(name)


@pytest.mark.django_db
def test_the_label_message_is_the_designs() -> None:
    assert MESSAGES["media_codes_label_unique"] == UNIQUE_MESSAGE
    assert MESSAGES["media_codes_label_chars"] == CHARS_MESSAGE


@pytest.mark.django_db
def test_a_case_only_change_of_an_items_own_label_is_allowed(admin: User) -> None:
    edit_label(admin, C, "magenta_box", "Magenta box")

    assert edit_label(admin, C, "magenta_box", "MAGENTA BOX").label == "MAGENTA BOX"


@pytest.mark.django_db
def test_the_same_label_in_two_lists_is_allowed(admin: User) -> None:
    add_item(admin, M, "M777", "Tub")  # not "Jar": a seeded container type

    assert add_item(admin, C, "jiffy_pot", "Tub").label == "Tub"


@pytest.mark.django_db
def test_check_label_free_on_its_own(admin: User) -> None:
    add_item(admin, C, "jiffy_pot", "Tub")

    services.check_label_free(C, "jiffy_pot", "TUB")
    services.check_label_free(M, "M001", "tub")
    assert refusal_of(
        lambda: services.check_label_free(C, "magenta_box", "tUB")
    ).rule == ("container_types_label_unique")


# ------------------------------------------- the race: the index decides (F3)
@pytest.mark.django_db(transaction=True)
def test_two_adds_of_tub_and_tub_at_once_the_second_is_refused(
    admin: User, app_db: AppConnection
) -> None:
    """The service sees no clash for either; the unique index refuses one."""
    outcome: list[object] = []

    def second_add() -> None:
        try:
            outcome.append(add_item(admin, C, "tub_2", "Tub"))
        except Refused as refused:
            outcome.append(refused.rule)
        finally:
            connection.close()

    with app_db.transaction():
        app_db.execute(
            b"SELECT set_config('cucumber.actor_id', %s, true)", [str(admin.pk)]
        )
        app_db.execute(
            b"INSERT INTO container_types (code, label, active)"
            b" VALUES ('tub_1', 'tub', true)"  # "Jar" is seeded
        )
        other = threading.Thread(target=second_add)
        other.start()
        time.sleep(0.5)  # the second add is now waiting on the index
    other.join(timeout=10)

    assert outcome == ["container_types_label_unique"]


# ------------------------------------------------- 0009's constant (F1, F2)
def postgres_class() -> str:
    """The class body of design §6, made from today's `unicodedata`."""
    points = [
        point
        for point in range(1, 0x110000)
        if not 0xD800 <= point <= 0xDFFF and is_hidden(point)
    ]
    ranges: list[tuple[int, int]] = []
    for point in points:
        if ranges and ranges[-1][1] == point - 1:
            ranges[-1] = (ranges[-1][0], point)
        else:
            ranges.append((point, point))

    def escaped(point: int) -> str:
        return f"\\u{point:04X}" if point <= 0xFFFF else f"\\U{point:08X}"

    return "".join(
        escaped(low) if low == high else f"{escaped(low)}-{escaped(high)}"
        for low, high in ranges
    )


def test_0009s_class_is_todays_unicodedata() -> None:
    step = importlib.import_module("cucumber.references.migrations.0009_label_rules")

    assert step.HIDDEN_CLASS == postgres_class()


def test_0009s_class_has_no_literal_invisible_character() -> None:
    step = importlib.import_module("cucumber.references.migrations.0009_label_rules")

    assert step.HIDDEN_CLASS.isascii()
    assert step.HIDDEN_CLASS.startswith("\\u0001-")
