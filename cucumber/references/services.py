"""Rules for the references app. Views call these; they never hold rules themselves.

The Admin-only writers (U0.9 design §3.3). Each does the same steps, in this
order, and writes nothing before step 4:

1. `require(by, EDIT_REFERENCE_LISTS)`;
2. is the change allowed on this list (`list_fixed`, `stages_order_fixed`,
   `locations_fixed`);
3. the inputs, trimmed: the code's format, the label, a switch-off's reason;
4. `database_refusals()` and `audited()`;
5. inside: lock the row (or check the code is free), the rules that need the
   database, then save.

`require` and `audited` are imported by name, so a test can replace them and
see that order (AC20). A call that changes nothing saves nothing, so the audit
trigger writes no row, and the item comes back as it is.
"""

import hashlib
import re
import unicodedata
from collections.abc import Callable
from dataclasses import replace
from itertools import count
from typing import Any

from django.contrib.auth.models import User
from django.db.models import Model, QuerySet, Value
from django.db.models.functions import Lower

from cucumber.accounts.permissions import Permission, require
from cucumber.core.audit import Reason, audited, require_reason
from cucumber.core.refusals import database_refusals, refuse
from cucumber.ids.reading import ID_KINDS
from cucumber.references.labels import far_too_long, has_hidden_character
from cucumber.references.lists import (
    LABEL_MAX_LENGTH,
    LIST_RULES,
    MEDIA_KEY_HASH,
    MEDIA_KEY_LETTERS,
    MEDIA_KEY_PREFIX,
    SUBCULTURE_DAYS_MAX,
    Change,
    ListName,
    ListRules,
    storable,
)
from cucumber.references.models import ReasonList
from cucumber.references.reading import Item, label_column, manager, rows

# A code's rules after its format (design §3.1); only genera has one.
FURTHER_CODE_RULES: dict[str, Callable[[str], bool]] = {
    # A typed ID never reads as an SKU (U0.8 AC5a).
    "genera_code_not_id_prefix": lambda code: code not in ID_KINDS,
}


def add_item(
    by: User, name: ListName, code: str, label: str, *, via: str | None = None
) -> Item:
    """Add a media code, genus or container type (AC6)."""
    rules = allowed(by, name, Change.ADD)
    new_code = checked_code(rules, code)
    new_label = checked_label(name, label)
    with database_refusals(), audited(by, via=via):
        if manager(name).filter(code=new_code).exists():
            raise refuse(f"{name.value}_pkey")
        check_label_free(name, new_code, new_label)
        manager(name).create(code=new_code, **{label_column(name): new_label})
    return Item(new_code, new_label, True)


def add_named(by: User, name: ListName, label: str, *, via: str | None = None) -> Item:
    """Add a media component or unit by its name; the key is made (U3.4a F7)."""
    allowed(by, name, Change.ADD)
    new_label = checked_label(name, label)
    with database_refusals(), audited(by, via=via):
        check_name_not_off(name, new_label)
        # No row has the empty key, so the check excludes nothing.
        check_label_free(name, "", new_label)
        new_code = free_key(name, new_label)
        manager(name).create(code=new_code, **{label_column(name): new_label})
    return Item(new_code, new_label, True)


def free_key(name: ListName, label: str) -> str:
    """The first made key no item holds. A relabelled item keeps its key, and
    case folding merges some names the label index keeps apart."""
    keys = (made_key(name, label, attempt) for attempt in count())
    return next(key for key in keys if not manager(name).filter(code=key).exists())


def made_key(name: ListName, label: str, attempt: int = 0) -> str:
    """The key of a media item named `label` (F7).

    Readable letters come from the NFKC, case-folded name; a hash of the
    NFC, case-folded name keeps two names that read alike apart (`2,4-D`,
    `2-4-D`). `attempt` above 0 changes the hash, for a key already held. Not
    secret: it only has to be unique and fit the code check.
    """
    folded = unicodedata.normalize("NFKC", label).casefold()
    readable = re.sub(r"[^a-z0-9]+", "_", folded).strip("_")
    letters = readable[:MEDIA_KEY_LETTERS].rstrip("_")
    hashed = unicodedata.normalize("NFC", label).casefold()
    if attempt:
        hashed = f"{hashed}\n{attempt}"  # no label holds a newline
    digest = hashlib.sha256(hashed.encode())
    return (
        f"{MEDIA_KEY_PREFIX[name.value]}{letters}_{digest.hexdigest()[:MEDIA_KEY_HASH]}"
    )


def edit_label(
    by: User, name: ListName, code: str, label: str, *, via: str | None = None
) -> Item:
    """Change an item's label; a genus's name (AC4, AC7)."""
    allowed(by, name, Change.LABEL)
    trimmed = code.strip()
    new_label = checked_label(name, label)
    with database_refusals(), audited(by, via=via):
        current = locked(name, trimmed)
        if current.label == new_label:
            return current
        check_label_free(name, current.code, new_label)
        save(name, current.code, {label_column(name): new_label})
    return replace(current, label=new_label)


def set_subculture_days(
    by: User, code: str, days: int | None, *, via: str | None = None
) -> Item:
    """Set or clear a stage's days between subcultures; blank clears (F9, AC16)."""
    allowed(by, ListName.STAGES, Change.SUBCULTURE_DAYS)
    if days is not None and not 1 <= days <= SUBCULTURE_DAYS_MAX:
        raise refuse("stages_subculture_days_positive")
    with database_refusals(), audited(by, via=via):
        current = locked(ListName.STAGES, code.strip())
        if current.subculture_days == days:
            return current
        save(ListName.STAGES, current.code, {"default_subculture_days": days})
    return replace(current, subculture_days=days)


def switch_off(
    by: User,
    name: ListName,
    code: str,
    reason: Reason | None,
    *,
    via: str | None = None,
) -> Item:
    """Switch an item off with an `archive` reason (AC10, AC11).

    The reason is asked even for an item already off, so the call always
    means the same thing (design §3.3).
    """
    allowed(by, name, Change.SWITCH_OFF)
    archive = require_reason(reason, ReasonList.ARCHIVE)
    return switched(by, name, code.strip(), active=False, via=via, reason=archive)


def switch_on(by: User, name: ListName, code: str, *, via: str | None = None) -> Item:
    """Switch an item back on; no reason asked (AC12)."""
    allowed(by, name, Change.SWITCH_ON)
    return switched(by, name, code.strip(), active=True, via=via, reason=None)


def switched(
    by: User,
    name: ListName,
    code: str,
    *,
    active: bool,
    via: str | None,
    reason: Reason | None,
) -> Item:
    """Steps 4 and 5 of a switch off or on."""
    with database_refusals(), audited(by, via=via, reason=reason):
        current = locked(name, code)
        if current.active == active:
            return current
        # A reserved stage has no place in the order (design §2.3).
        if active and name is ListName.STAGES and current.sort_order is None:
            raise refuse("stages_active_needs_sort_order")
        save(name, code, {"active": active})
    return replace(current, active=active)


# ----------------------------------------------------------------- the steps


def allowed(by: User, name: ListName, change: Change) -> ListRules:
    """Steps 1 and 2: the matrix row for this change, then a change this list
    takes. A change not named in `changed_by` needs the Admin (U3.4a §4.3)."""
    rules = LIST_RULES[name]
    row = dict(rules.changed_by).get(change, Permission.EDIT_REFERENCE_LISTS)
    require(by, Permission(row))
    if change not in rules.allowed:
        raise refuse(rules.refused_as)
    return rules


def checked_code(rules: ListRules, code: str) -> str:
    """Step 3: the code, trimmed, fits its list's rules, in order (AC6).

    Nothing is upper-cased for the person: `m001` is a format error.
    """
    trimmed = code.strip()
    format_rule, *further_rules = rules.code_rules
    if rules.code_pattern is None or not re.fullmatch(rules.code_pattern, trimmed):
        raise refuse(format_rule)
    for rule in further_rules:
        if not FURTHER_CODE_RULES[rule](trimmed):
            raise refuse(rule)
    return trimmed


def checked_label(name: ListName, label: str) -> str:
    """Step 3: the label in NFC, trimmed, is not blank, at most 100 characters
    as stored, and holds no hidden or control character (U0.10b AC33)."""
    if far_too_long(label, LABEL_MAX_LENGTH):
        raise refuse(label_rule(name))
    text = unicodedata.normalize("NFC", label).strip()
    if not text or len(text) > LABEL_MAX_LENGTH or not storable(text):
        raise refuse(label_rule(name))
    if has_hidden_character(text):
        raise refuse(f"{name.value}_label_chars")
    return text


def label_rule(name: ListName) -> str:
    """The rule a bad label breaks (design §7)."""
    if name is ListName.GENERA:
        return "genera_name_valid"
    return f"{name.value}_label_valid"


def unique_rule(name: ListName) -> str:
    """The rule a label taken in its list breaks (U0.10b design §5)."""
    if name is ListName.GENERA:
        return "genera_name_unique"
    return f"{name.value}_label_unique"


def locked(name: ListName, code: str) -> Item:
    """Step 5: the item, its row locked; `list_item_unknown` if there is none."""
    if not storable(code):
        raise refuse("list_item_unknown")
    row = rows(name).select_for_update(no_key=True).filter(code=code).first()
    if row is None:
        raise refuse("list_item_unknown")
    return Item(*row)


def check_label_free(name: ListName, code: str, label: str) -> None:
    """No other item in the list has this label, in any letter case (AC33).

    The database's `lower()`, as the unique index uses, so both agree. Not
    the race guard: an add locks no row, so the index decides a tie.
    shortcut: lower() is simple lower-casing under the database's collation,
    not a full case fold (`Straße` and `STRASSE`, `σ` and `ς` stay apart);
    move to an ICU collation if lists hold such.
    """
    if labelled(name, label).exclude(code=code).exists():
        raise refuse(unique_rule(name))


def check_name_not_off(name: ListName, label: str) -> None:
    """A name held by a switched-off item says so: adding it would do nothing
    the person can see (U3.4a G4)."""
    if labelled(name, label).filter(active=False).exists():
        raise refuse(f"{name.value}_label_off")


def labelled(name: ListName, label: str) -> QuerySet[Model]:
    """The items with this label in any letter case."""
    folded = manager(name).annotate(folded=Lower(label_column(name)))
    return folded.filter(folded=Lower(Value(label)))


def save(name: ListName, code: str, changes: dict[str, Any]) -> None:
    """One UPDATE of the changed column only, so the owner-only triggers and
    the audit row see just that change."""
    manager(name).filter(code=code).update(**changes)
