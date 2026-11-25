"""U3.4a AC6a, AC8, AC9, design §3.2, §4.3, §4.4, F7, F8: the media lists.

`media_components` and `media_units` are lists shaped like `sale_channels`;
the shared U0.9 list tests cover them once `support.py` names them. A worker
*adds* to them and to `media_codes` (`edit_media`); relabel, switch off and
switch on stay with the Admin (`edit_reference_lists`). A component or unit
is added by name and its key is made for it (F7).

Red until G3: `ListName` has no media lists, `add_named` is a stub,
`ListRules` has no `changed_by`, and the tables don't exist.
"""

import hashlib
import re
import unicodedata
from types import SimpleNamespace

import pytest
from django.contrib.auth.models import User

from cucumber.accounts.permissions import Permission
from cucumber.batches.tests.test_batch_pages import client_of, words
from cucumber.core.audit import Reason
from cucumber.core.tests.rows import fetch_one
from cucumber.core.tests.stock import not_allowed, refused
from cucumber.core.tests.trail import NO_LONGER_USED
from cucumber.references import services
from cucumber.references.lists import (
    EDITABLE_TABLES,
    LIST_RULES,
    Change,
    ListName,
    ListRules,
)
from cucumber.references.reading import TABLES
from cucumber.references.services import (
    add_item,
    add_named,
    edit_label,
    switch_off,
    switch_on,
)
from cucumber.references.tests import support

pytestmark = pytest.mark.django_db

COMPONENTS = "media_components"
UNITS = "media_units"
MEDIA_LISTS = [COMPONENTS, UNITS]
PREFIX = {COMPONENTS: "cmp_", UNITS: "unit_"}
KEY_MAX = 32
CODE_PATTERN = r"^[a-z][a-z0-9_]{1,31}$"
NOT_ADMIN_CHANGES = [Change.LABEL, Change.SWITCH_OFF, Change.SWITCH_ON]


def listed(name: str) -> ListName:
    return ListName(name)


def names(found: object) -> set[str]:
    return {str(getattr(name, "value", name)) for name in found}  # type: ignore[attr-defined]


def hash_of(label: str) -> str:
    """Design F7: the first 10 hex characters of the SHA-256 of the name in
    NFC, case-folded."""
    folded = unicodedata.normalize("NFC", label).casefold()
    return hashlib.sha256(folded.encode()).hexdigest()[:10]


def active_of(name: str, code: str) -> bool:
    return bool(fetch_one(f"SELECT active FROM {name} WHERE code = %s", [code])[0])  # noqa: S608


# ------------------------------------------- §4.4: wired like every list


@pytest.mark.parametrize("name", MEDIA_LISTS)
def test_each_media_list_is_a_list_name_with_a_table(name: str) -> None:
    assert name in names(ListName)
    assert name in EDITABLE_TABLES
    assert name in names(TABLES)


@pytest.mark.parametrize("name", MEDIA_LISTS)
@pytest.mark.parametrize("table", ["LABEL_RULE", "ADDABLE", "SWITCHABLE"])
def test_the_shared_list_tests_cover_the_media_lists(name: str, table: str) -> None:
    assert name in names(getattr(support, table))


@pytest.mark.parametrize("name", MEDIA_LISTS)
def test_a_bad_label_is_refused_by_the_list_s_own_rule(name: str) -> None:
    by_name = {str(key.value): rule for key, rule in support.LABEL_RULE.items()}

    assert by_name[name] == f"{name}_label_valid"


@pytest.mark.parametrize("name", MEDIA_LISTS)
def test_the_admin_finds_both_lists_on_the_lists_page(admin: User, name: str) -> None:
    """F8: relabel and switch off on `/lists/`, with no new page."""
    shown = words(client_of(admin).get("/lists/"))

    assert {COMPONENTS: "Media components", UNITS: "Media units"}[name] in shown


# ------------------------------------------------ §4.3: who may change what


def test_changed_by_names_only_real_matrix_rows() -> None:
    """A typo in a row name fails here, not at the button."""
    for rules in LIST_RULES.values():
        for _, row in rules.changed_by:
            assert row in {str(permission) for permission in Permission}, rules.name


def test_changed_by_is_a_tuple_so_the_rules_stay_hashable() -> None:
    assert all(isinstance(rules.changed_by, tuple) for rules in LIST_RULES.values())
    assert len(set(LIST_RULES.values())) == len(LIST_RULES)


@pytest.mark.parametrize("name", ["media_codes", *MEDIA_LISTS])
def test_only_an_add_on_a_media_list_is_a_workers_change(name: str) -> None:
    assert dict(LIST_RULES[listed(name)].changed_by) == {Change.ADD: "edit_media"}


def test_every_other_list_still_needs_the_admin_for_every_change() -> None:
    """AC8: `edit_reference_lists` is unchanged for every other list."""
    others = [
        rules
        for rules in LIST_RULES.values()
        if rules.name.value not in {"media_codes", *MEDIA_LISTS}
    ]

    assert others
    assert all(rules.changed_by == () for rules in others)


def test_list_rules_default_to_no_per_change_row() -> None:
    plain = ListRules(listed("stages"), frozenset(), "", None, (), "code")

    assert plain.changed_by == ()


# ------------------------------------------- AC9: a worker adds a media code


@pytest.mark.parametrize("who", ["admin", "supervisor", "tech"])
def test_ac9_a_worker_adds_a_media_code(
    who: str, request: pytest.FixtureRequest
) -> None:
    person: User = request.getfixturevalue(who)

    added = add_item(person, ListName.MEDIA_CODES, "M005", "MS with charcoal")

    assert added.code == "M005"
    assert active_of("media_codes", "M005")


@pytest.mark.parametrize("who", ["read_only", "no_role"])
def test_ac9_read_only_cannot_add_a_media_code(
    who: str, request: pytest.FixtureRequest
) -> None:
    person: User = request.getfixturevalue(who)

    with support.nothing_written(ListName.MEDIA_CODES), not_allowed():
        add_item(person, ListName.MEDIA_CODES, "M005", "New")


@pytest.mark.parametrize(
    "change",
    [
        lambda who: edit_label(who, ListName.MEDIA_CODES, "M001", "Half MS"),
        lambda who: switch_off(
            who, ListName.MEDIA_CODES, "M001", Reason(NO_LONGER_USED)
        ),
        lambda who: switch_on(who, ListName.MEDIA_CODES, "M001"),
    ],
    ids=["label", "off", "on"],
)
def test_ac9_a_tech_cannot_relabel_or_switch_a_media_code(
    tech: User, change: object
) -> None:
    support.switched_off(ListName.MEDIA_CODES, "M004")

    with support.nothing_written(ListName.MEDIA_CODES), not_allowed():
        change(tech)  # type: ignore[operator]


def test_a_tech_still_cannot_add_to_any_other_list(tech: User) -> None:
    with not_allowed():
        add_item(tech, ListName.GENERA, "XYZ", "Xyzia")
    with not_allowed():
        add_item(tech, ListName.SALE_CHANNELS, "market_stall", "Market stall")


# ------------------------------------- AC6a: components and units by name


@pytest.mark.parametrize("name", MEDIA_LISTS)
@pytest.mark.parametrize("who", ["admin", "supervisor", "tech"])
def test_ac6a_a_worker_adds_a_component_or_unit_by_name(
    name: str, who: str, request: pytest.FixtureRequest
) -> None:
    person: User = request.getfixturevalue(who)

    added = add_named(person, listed(name), "Kinetin")

    assert added.label == "Kinetin"
    assert added.active
    assert active_of(name, added.code)


@pytest.mark.parametrize("name", MEDIA_LISTS)
@pytest.mark.parametrize("who", ["read_only", "no_role"])
def test_ac6a_read_only_cannot_add_one(
    name: str, who: str, request: pytest.FixtureRequest
) -> None:
    person: User = request.getfixturevalue(who)

    with not_allowed():
        add_named(person, listed(name), "Kinetin")


def test_ac6a_a_switched_off_account_cannot_add_one(deactivated_tech: User) -> None:
    with not_allowed("account_not_active"):
        add_named(deactivated_tech, listed(COMPONENTS), "Kinetin")


@pytest.mark.parametrize("name", MEDIA_LISTS)
@pytest.mark.parametrize("again", ["Kinetin", "KINETIN", " kinetin "])
def test_ac6a_the_same_name_in_any_case_is_a_duplicate(
    tech: User, name: str, again: str
) -> None:
    add_named(tech, listed(name), "Kinetin")

    with refused(f"{name}_label_unique"):
        add_named(tech, listed(name), again)


@pytest.mark.parametrize("name", MEDIA_LISTS)
@pytest.mark.parametrize("label", ["", "   ", "x" * 101])
def test_ac6a_a_blank_or_long_name_is_refused(
    tech: User, name: str, label: str
) -> None:
    with refused(f"{name}_label_valid"):
        add_named(tech, listed(name), label)


@pytest.mark.parametrize("name", MEDIA_LISTS)
def test_ac6a_a_name_with_a_hidden_character_is_refused(tech: User, name: str) -> None:
    with refused(f"{name}_label_chars"):
        add_named(tech, listed(name), "BA​")


@pytest.mark.parametrize("name", MEDIA_LISTS)
@pytest.mark.parametrize(
    "change",
    [
        lambda who, name, code: edit_label(who, name, code, "Other"),
        lambda who, name, code: switch_off(who, name, code, Reason(NO_LONGER_USED)),
        lambda who, name, code: switch_on(who, name, code),
    ],
    ids=["label", "off", "on"],
)
def test_ac6a_f8_only_the_admin_relabels_or_switches_a_component_or_unit(
    admin: User, tech: User, name: str, change: object
) -> None:
    code = add_named(tech, listed(name), "Kinetin").code

    with not_allowed():
        change(tech, listed(name), code)  # type: ignore[operator]
    change(admin, listed(name), code)  # type: ignore[operator]


@pytest.mark.parametrize("name", MEDIA_LISTS)
def test_an_add_never_switches_a_switched_off_item_back_on(
    admin: User, tech: User, name: str
) -> None:
    code = add_named(tech, listed(name), "Kinetin").code
    switch_off(admin, listed(name), code, Reason(NO_LONGER_USED))

    with refused(f"{name}_label_off"):
        add_named(tech, listed(name), "kinetin")

    assert active_of(name, code) is False


# ------------------------------------------------------ F7: the made-up key


@pytest.mark.parametrize("name", MEDIA_LISTS)
@pytest.mark.parametrize(
    "label",
    [
        "BA",
        "2,4-D",  # digit first, comma and hyphen
        "Myo-inositol (vitamin)",
        "น้ำมะพร้าว",  # Thai: coconut water
        "Ｋｉｎｅｔｉｎ",  # full-width letters, folded by NFKC
        "a" * 100,  # the longest name
        "mg/L",
        "µmol/L",
    ],
)
def test_f7_the_key_is_prefix_fold_and_hash_and_fits_the_code_check(
    tech: User, name: str, label: str
) -> None:
    code = add_named(tech, listed(name), label).code

    assert re.fullmatch(CODE_PATTERN, code), code
    assert len(code) <= KEY_MAX
    assert code.startswith(PREFIX[name])
    assert code.endswith(f"_{hash_of(label)}")
    middle = code.removeprefix(PREFIX[name]).removesuffix(f"_{hash_of(label)}")
    assert len(middle) <= 12
    assert re.fullmatch(r"[a-z0-9_]*", middle)


def test_f7_a_readable_name_keeps_its_letters_in_the_key(tech: User) -> None:
    code = add_named(tech, listed(COMPONENTS), "BA").code

    assert code == f"cmp_ba_{hash_of('BA')}"


@pytest.mark.parametrize("name", MEDIA_LISTS)
def test_f7_two_names_that_fold_alike_get_two_keys(tech: User, name: str) -> None:
    """`2,4-D` and `2-4-D` fold to the same letters; the hash keeps them apart,
    so a name taken first never blocks another (review: security 4)."""
    first = add_named(tech, listed(name), "2,4-D").code
    second = add_named(tech, listed(name), "2-4-D").code

    assert first != second


@pytest.mark.parametrize("name", MEDIA_LISTS)
def test_f7_two_thai_names_get_two_keys(tech: User, name: str) -> None:
    first = add_named(tech, listed(name), "น้ำมะพร้าว").code
    second = add_named(tech, listed(name), "กล้วย").code

    assert first != second


def test_f7_the_key_is_never_shown(admin: User, tech: User) -> None:
    code = add_named(tech, listed(COMPONENTS), "Kinetin").code

    page = client_of(admin).get("/lists/")

    assert "Kinetin" in words(page)
    assert code not in words(page)


def test_the_list_pages_stay_admin_only(tech: User) -> None:
    """§4.3: workers add from the recipe page; `/lists/` is still the Admin's."""
    assert client_of(tech).get(f"/lists/{COMPONENTS}/new-item/").status_code == 403


# ------------------------------------------------------------ G4 review fixes


@pytest.mark.parametrize("name", MEDIA_LISTS)
def test_g4_a_name_freed_by_a_relabel_can_be_added_again(
    admin: User, tech: User, name: str
) -> None:
    first = add_named(tech, listed(name), "Kinetin").code
    edit_label(admin, listed(name), first, "Kinetin (old)")

    again = add_named(tech, listed(name), "Kinetin").code

    assert again != first
    assert re.fullmatch(CODE_PATTERN, again)


@pytest.mark.parametrize("name", MEDIA_LISTS)
def test_g4_two_names_the_hash_cannot_tell_apart_both_fit(
    tech: User, name: str
) -> None:
    """`casefold` merges these; the database's `lower()` keeps them apart."""
    first = add_named(tech, listed(name), "Straße").code

    assert add_named(tech, listed(name), "STRASSE").code != first


@pytest.mark.parametrize("name", MEDIA_LISTS)
def test_g4_a_huge_name_is_refused_before_it_is_normalised(
    tech: User, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    def never(*args: object) -> str:
        raise AssertionError("normalised before the length check")

    # The module's own name only: pytest itself normalises text.
    monkeypatch.setattr(services, "unicodedata", SimpleNamespace(normalize=never))

    with refused(f"{name}_label_valid"):
        add_named(tech, listed(name), "a" + "\u0301\u0316" * 20_000)


@pytest.mark.parametrize("name", MEDIA_LISTS)
def test_g4_the_admin_adds_by_name_alone(admin: User, name: str) -> None:
    client = client_of(admin)
    address = f"/lists/{name}/new-item/"

    page = client.get(address).content.decode()
    response = client.post(address, {"label": "Kinetin", "code": "typed_key"})

    assert 'name="code"' not in page
    assert "A code is never changed" not in page
    code = str(
        fetch_one(f"SELECT code FROM {name} WHERE label = 'Kinetin'")[0]  # noqa: S608
    )
    assert code == f"{PREFIX[name]}kinetin_{hash_of('Kinetin')}"
    assert response["Location"] == f"/lists/{name}/{code}/"
