"""Rules for the plants app. Views call these; they never hold rules themselves."""

import unicodedata
from dataclasses import dataclass
from enum import StrEnum

from django.contrib.auth.models import User
from django.db import connection
from django.db.models import Q, QuerySet, Value
from waffle.models import Flag

from cucumber.accounts.permissions import (
    NotAllowed,
    Permission,
    may,
    require,
    standing,
)
from cucumber.core.audit import audited
from cucumber.core.expressions import TransactionNow
from cucumber.core.refusals import (
    Refused,
    database_refusals,
    message_for,
    refuse,
)
from cucumber.events.permissions import UNDO_WINDOW
from cucumber.ids.formats import plant_id as plant_label
from cucumber.ids.issuing import issue_next_sku
from cucumber.plants.models import (
    Plant,
    PlantSource,
    PlantStatus,
    PlantStatusChange,
    Sku,
    name_key_of,
)
from cucumber.plants.names import genus_word_fix
from cucumber.references.labels import has_hidden_character
from cucumber.references.lists import ListName
from cucumber.references.models import Genus
from cucumber.references.reading import check_active

GENUS_RECLASSIFIED = "genus reclassified"
PLANTS_ADD_FLAG = "plants_add"


def zoho_link_missing() -> QuerySet[Plant]:
    """Purchased plants still missing their vendor or Zoho reference (Q2, AC5).

    The Admin's weekly "Zoho link missing" list: `source = 'purchase'` and no
    vendor or no `zoho_ref`, leaving out voided plants (design §2.2).
    """
    return (
        Plant.objects.filter(source=PlantSource.PURCHASE)
        .filter(Q(vendor__isnull=True) | Q(zoho_ref__isnull=True))
        .exclude(status=PlantStatus.VOIDED)
        .order_by("id")
    )


def reclassify_genus(admin: User, plant_id: int, genus_code: str) -> Plant:
    """Move a plant to another genus (Admin only; Q1, AC4b, design §2.2).

    A plant with an SKU gets the next SKU for the new genus; its old SKU
    becomes a former SKU, still found by search and never issued again. The
    change is logged in `plant_status_changes` with reason "genus reclassified".
    """
    with database_refusals(), audited(admin):
        require(admin, Permission.RECLASSIFY_GENUS)
        check_active(ListName.GENERA, genus_code)  # the genus is picked (U0.9 AC13)
        plant = Plant.objects.select_for_update(no_key=True).filter(pk=plant_id).first()
        if plant is None:
            raise refuse("plant_not_found")
        if plant.genus_id == genus_code:
            raise refuse("plant_same_genus")
        new_sku = None
        if plant.sku_id is not None:
            # The (sku, id) link is checked at once: issue the SKU first (§3.4).
            new_sku = issue_next_sku(plant_id, genus_code, admin)
        # Genus and SKU change in one update, as the static-SKU trigger needs.
        changes = {"genus_id": genus_code, "sku_id": new_sku or plant.sku_id}
        Plant.objects.filter(pk=plant_id).update(**changes)
        PlantStatusChange.objects.create(
            plant_id=plant_id,
            from_status=plant.status,
            to_status=plant.status,
            sku_assigned=new_sku,
            changed_by=admin,
            reason=GENUS_RECLASSIFIED,
        )
    return Plant.objects.get(pk=plant_id)


# ----------------------------------------------- U1.1: register and correct
# Contracts from design §6; the bodies come with G3 (U1.1 G2 stubs).
FIX_WINDOW = UNDO_WINDOW  # one 10 minutes, one constant (design §6.3)
LONGEST_NAME = 200
LONGEST_NOTE = 1000


class PlantField(StrEnum):
    """The fields a correction may change (AC14), by column name."""

    NAME = "full_name"
    SOURCE = "source"
    SOURCE_NOTE = "source_note"
    NOTES = "notes"


@dataclass(frozen=True)
class NewPlant:
    genus_code: str
    full_name: str
    held: bool
    source: str | None = None
    source_note: str = ""
    notes: str = ""
    keep_genus_word: bool = False


@dataclass(frozen=True)
class PlantChanges:
    """What a Correct form posted; `None` is a field the form didn't show."""

    full_name: str | None = None
    source: str | None = None
    source_note: str | None = None
    notes: str | None = None
    keep_genus_word: bool = False


class NameTaken(Refused):
    """AC7: a non-voided plant in this genus already has this name."""

    def __init__(self, plant: Plant, message: str) -> None:
        super().__init__("plant_name_unique_in_genus", message)
        self.plant = plant


class GenusWordRefused(Refused):
    """AC8: the name starts with its genus; `fixed` is the name without it."""

    def __init__(self, fixed: str, message: str) -> None:
        super().__init__("plant_name_starts_with_genus", message)
        self.fixed = fixed


class NoteRefused(Refused):
    """A note rule broke; `field` is the note it was (source_note or notes)."""

    def __init__(self, rule: str, field: str) -> None:
        super().__init__(rule, message_for(rule))
        self.field = field


def may_add_plants(user: User) -> bool:
    """The flag is on for this account and its role may register (AC12)."""
    current = standing(user)
    if not current.is_active or not may(current.role, Permission.LOG_WORK):
        return False
    flag = Flag.objects.filter(name=PLANTS_ADD_FLAG).first()
    return flag is not None and bool(flag.is_active_for_user(user))  # missing is off


def tidy_text(text: str) -> str:
    """NFC, every space-like character a plain space, trimmed (review F4)."""
    folded = unicodedata.normalize("NFC", text)
    spaced = "".join(" " if unicodedata.category(c) == "Zs" else c for c in folded)
    return spaced.strip()


def _checked_note(text: str, field: str) -> str:
    note = tidy_text(text)
    if has_hidden_character(note):
        raise NoteRefused("plant_note_chars", field)
    if len(note) > LONGEST_NOTE:
        raise NoteRefused("plant_note_too_long", field)
    return note


def checked_name(genus: Genus, typed: str, by: User, keep_genus_word: bool) -> str:
    """The name as it is stored, or a refusal (design §6.2, AC8)."""
    if keep_genus_word and not may(standing(by).role, Permission.CORRECT_PLANT_NAME):
        raise NotAllowed("role_not_allowed")
    name = tidy_text(typed)
    if not name or "?" in name:
        raise refuse("plant_name_valid")
    if len(name) > LONGEST_NAME:
        raise refuse("plant_name_too_long")
    if has_hidden_character(name):
        raise refuse("plant_name_chars")
    fixed = genus_word_fix(genus.name, name)
    if fixed is not None and not keep_genus_word:
        rule = "plant_name_starts_with_genus" if fixed else "plant_name_is_the_genus"
        raise GenusWordRefused(fixed, message_for(rule))
    return name


def _key_of(genus_code: str, name: str) -> str:
    """The name key, worked out by the database as the column is."""
    keys = Genus.objects.filter(pk=genus_code).annotate(key=name_key_of(Value(name)))
    return str(keys.values_list("key", flat=True).get())


def _lock_name(genus_code: str, key: str) -> None:
    """One save of a name at a time (review F1); held until the transaction ends."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_advisory_xact_lock(hashtext(%s))", [f"{genus_code}:{key}"]
        )


def _holder_of(genus_code: str, key: str, besides: int | None = None) -> Plant | None:
    """The non-voided plant in this genus with this name key."""
    holders = Plant.objects.exclude(status=PlantStatus.VOIDED).filter(
        genus_id=genus_code, name_key=key
    )
    if besides is not None:
        holders = holders.exclude(pk=besides)
    return holders.select_related("genus").first()


def _name_taken(plant: Plant) -> NameTaken:
    rule = (
        "plant_name_taken_retired"
        if plant.status == PlantStatus.RETIRED
        else ("plant_name_taken")
    )
    label = plant.sku_id or plant_label(plant.pk)
    message = message_for(rule).format(
        label=label, name=f"{plant.genus.name} {plant.full_name}"
    )
    return NameTaken(plant, message)


def _same_save_again(by: User, plant: Plant, wanted: dict[str, object]) -> bool:
    """A second tap: the same person, inside the window, saying the same thing."""
    recent = Plant.objects.filter(
        pk=plant.pk,
        created_by=by,
        created_at__gt=TransactionNow() - FIX_WINDOW,
    )
    same = all(getattr(plant, name) == value for name, value in wanted.items())
    return same and recent.exists()


def saved_a_moment_ago(by: User, genus_code: str, name: str) -> bool:
    """Did `by` register this very name within `FIX_WINDOW`? A second tap, so the
    duplicates step has nothing to say (the service lands them on the plant)."""
    holder = _holder_of(genus_code, _key_of(genus_code, tidy_text(name)))
    return holder is not None and _same_save_again(by, holder, {})


def register_plant(by: User, form: NewPlant) -> tuple[Plant, bool]:
    """Save a new plant, or land on the one a second tap already saved."""
    require(by, Permission.LOG_WORK)
    if not may_add_plants(by):
        raise refuse("plants_add_off")
    return insert_plant(by, form)


def insert_plant(by: User, form: NewPlant) -> tuple[Plant, bool]:
    """`register_plant` without its `plants_add` flag check (U1.10a §4.5).

    Every other rule stays here, so the importer cannot skip one (F12).
    """
    require(by, Permission.LOG_WORK)
    check_active(ListName.GENERA, form.genus_code)
    genus = Genus.objects.get(pk=form.genus_code)
    name = checked_name(genus, form.full_name, by, form.keep_genus_word)
    source = form.source or None
    if form.held and source is None:
        raise refuse("plant_source_required")
    note, notes = (
        _checked_note(form.source_note, "source_note"),
        _checked_note(form.notes, "notes"),
    )
    wanted: dict[str, object] = {
        "status": PlantStatus.COLLECTION if form.held else PlantStatus.CANDIDATE,
        "source": source,
        "source_note": note or None,
        "notes": notes,
    }
    key = _key_of(genus.code, name)
    with database_refusals(), audited(by):
        _lock_name(genus.code, key)
        holder = _holder_of(genus.code, key)
        if holder is None:
            plant = Plant.objects.create(
                genus_id=genus.code, full_name=name, created_by=by, **wanted
            )
            return Plant.objects.get(pk=plant.pk), True
        if _same_save_again(by, holder, wanted):
            return holder, False
        raise _name_taken(holder)


def _in_window(user: User, plant: Plant) -> bool:
    """Registered by `user` within `FIX_WINDOW`, by the database's clock."""
    return Plant.objects.filter(
        pk=plant.pk,
        created_by_id=user.pk,
        created_at__gt=TransactionNow() - FIX_WINDOW,
    ).exists()


def fields_open_to(user: User, plant: Plant) -> frozenset[PlantField]:
    """Which fields this person may change on this plant now (AC14).

    Built only from the matrix rows and two facts about the plant.
    """
    current = standing(user)
    if not current.is_active or plant.status == PlantStatus.VOIDED:
        return frozenset()
    role = current.role
    if may(role, Permission.CORRECT_PLANT_NAME):
        return frozenset(PlantField)
    if may(role, Permission.FIX_OWN_PLANT) and _in_window(user, plant):
        return frozenset(PlantField)
    if not may(role, Permission.EDIT_PLANT_NOTES):
        return frozenset()
    linked = plant.vendor_id is not None or plant.zoho_ref is not None
    notes = {PlantField.SOURCE_NOTE, PlantField.NOTES}
    return frozenset(notes if linked else notes | {PlantField.SOURCE})


def _wanted_changes(plant: Plant, changes: PlantChanges) -> dict[str, str | None]:
    """The fields that differ from what is stored, cleaned (unchanged ones go)."""
    posted: dict[str, str | None] = {}
    if changes.full_name is not None:
        posted["full_name"] = tidy_text(changes.full_name)
    if changes.source is not None:
        posted["source"] = changes.source or None
    if changes.source_note is not None:
        posted["source_note"] = (
            _checked_note(changes.source_note, "source_note") or None
        )
    if changes.notes is not None:
        posted["notes"] = _checked_note(changes.notes, "notes")
    return {k: v for k, v in posted.items() if getattr(plant, k) != v}


def correct_plant(by: User, plant_id: int, changes: PlantChanges) -> Plant:
    """Change the fields this person may (design §6.3); the trigger logs old and new."""
    require(by, Permission.VIEW_PLANTS)
    with database_refusals(), audited(by):
        plant = (
            Plant.objects.select_for_update(no_key=True)
            .select_related("genus")
            .filter(pk=plant_id)
            .first()
        )
        if plant is None:
            raise refuse("plant_not_found")
        wanted = _wanted_changes(plant, changes)
        closed = {PlantField(name) for name in wanted} - fields_open_to(by, plant)
        if closed:
            mine = plant.created_by_id == by.pk and may(
                standing(by).role, Permission.FIX_OWN_PLANT
            )
            if mine and plant.status != PlantStatus.VOIDED:
                raise refuse("plant_fix_too_late")
            raise NotAllowed("role_not_allowed")
        if "full_name" in wanted:
            name = checked_name(
                plant.genus, str(wanted["full_name"]), by, changes.keep_genus_word
            )
            wanted["full_name"] = name
            key = _key_of(plant.genus_id, name)
            _lock_name(plant.genus_id, key)
            holder = _holder_of(plant.genus_id, key, besides=plant.pk)
            if holder is not None:
                raise _name_taken(holder)
        if wanted:
            Plant.objects.filter(pk=plant.pk).update(**wanted)
    return Plant.objects.get(pk=plant.pk)


def former_skus(plant_id: int) -> list[str]:
    """The plant's SKUs other than its current one, oldest first."""
    current = Plant.objects.filter(pk=plant_id).values_list("sku", flat=True).first()
    former = Sku.objects.filter(plant_id=plant_id).exclude(pk=current)
    return list(former.order_by("assigned_at", "sku").values_list("sku", flat=True))
