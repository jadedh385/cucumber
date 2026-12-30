"""The permission matrix: who may do what (U0.6 design §2, AC3).

One module holds every "who may do what". Pages, services, templates and the
generated tests all read it; nothing else decides. Each row lists its roles
in full, so a row reads the same as the spec's table.

A "✅ except" cell stays ✅ here: the exception is a rule in the service
(`narrowed_by` names it), because it depends on the event, not only on the
role.
"""

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, TypeVar

from django.contrib.auth.models import AnonymousUser, User
from django.core.exceptions import PermissionDenied

from cucumber.core.refusals import message_for

View = TypeVar("View", bound=Callable[..., Any])


class Role(StrEnum):
    """The four roles, by their group names (U0.2 design §2.7)."""

    ADMIN = "admin"
    SUPERVISOR = "supervisor"
    TECH = "tech"
    READ_ONLY = "read_only"


class Permission(StrEnum):
    """One per matrix row."""

    LOG_WORK = "log_work"
    SPLIT_CLOSE_LOSS = "split_close_loss"
    RELEASE_QUARANTINE = "release_quarantine"
    UNDO_OWN = "undo_own"
    REVIEW_EVENTS = "review_events"
    VOID_OR_CORRECT = "void_or_correct"
    REVIEW_VOIDS = "review_voids"
    ENTER_FOR_OTHERS = "enter_for_others"
    PROMOTE_PLANT = "promote_plant"
    PLANT_LIFECYCLE = "plant_lifecycle"
    RECLASSIFY_GENUS = "reclassify_genus"
    # U1.1 design §12
    VIEW_PLANTS = "view_plants"
    EDIT_PLANT_NOTES = "edit_plant_notes"
    CORRECT_PLANT_NAME = "correct_plant_name"
    FIX_OWN_PLANT = "fix_own_plant"
    # U1.11 design §7
    CORRECT_BATCH_CONTAINER = "correct_batch_container"
    FIX_OWN_BATCH_CONTAINER = "fix_own_batch_container"
    RESERVE = "reserve"  # U5.7 design §7
    ZOHO_LINK = "zoho_link"
    EDIT_REFERENCE_LISTS = "edit_reference_lists"
    # U3.4a design §7
    EDIT_MEDIA = "edit_media"
    VIEW_MEDIA = "view_media"
    SEE_ZOHO_REFS = "see_zoho_refs"
    SEE_EMPTY_BATCHES = "see_empty_batches"  # U1.3 design §9
    VIEW_DASHBOARDS = "view_dashboards"
    # U5.1a design §7
    VIEW_STAFF_CONTAMINATION = "view_staff_contamination"
    VIEW_OWN_STAFF_CONTAMINATION = "view_own_staff_contamination"
    MANAGE_USERS = "manage_users"
    OWN_ACCOUNT = "own_account"


class Built(StrEnum):
    """Where a row is checked today; LATER rows have no page or service yet."""

    PAGES = "pages"
    SERVICES = "services"
    BOTH = "both"
    LATER = "later"


@dataclass(frozen=True)
class Row:
    """One row of the matrix. `None` in `allowed` is an account with no role."""

    permission: Permission
    label: str
    allowed: frozenset[Role | None]
    narrowed_by: str = ""
    refused_as: str = "role_not_allowed"
    built: Built = Built.LATER


EVERY_ROLE: frozenset[Role | None] = frozenset(Role)
WORKERS: frozenset[Role | None] = frozenset({Role.ADMIN, Role.SUPERVISOR, Role.TECH})
REVIEWERS: frozenset[Role | None] = frozenset({Role.ADMIN, Role.SUPERVISOR})
ADMIN_ONLY: frozenset[Role | None] = frozenset({Role.ADMIN})

MATRIX: tuple[Row, ...] = (
    Row(
        Permission.LOG_WORK,
        "Register plant, create batch, log events",
        WORKERS,
        narrowed_by="staff_must_be_you",
        built=Built.BOTH,  # the Register page too (U1.1)
    ),
    Row(
        Permission.SPLIT_CLOSE_LOSS,
        "Split, close, record loss, quarantine",
        WORKERS,
        narrowed_by="staff_must_be_you",
        built=Built.BOTH,
    ),
    Row(
        Permission.RELEASE_QUARANTINE,
        "Release a batch from quarantine",
        WORKERS,
        narrowed_by="staff_must_be_you",
        built=Built.BOTH,
    ),
    Row(
        Permission.UNDO_OWN,
        "Undo an entry they did or saved, within 10 minutes",
        WORKERS,
        narrowed_by="undo_not_yours, undo_too_late",
        built=Built.BOTH,
    ),
    Row(
        Permission.REVIEW_EVENTS,
        "Review events",
        REVIEWERS,
        narrowed_by="review_not_allowed",
        built=Built.BOTH,
    ),
    Row(
        Permission.VOID_OR_CORRECT,
        "Void or correct an event",
        REVIEWERS,
        narrowed_by="fix_own_entry",
        built=Built.BOTH,
    ),
    Row(
        Permission.REVIEW_VOIDS,
        "Review Voids (including Undo)",
        ADMIN_ONLY,
        built=Built.SERVICES,
    ),
    Row(
        Permission.ENTER_FOR_OTHERS,
        "Enter work done by another staff member",
        REVIEWERS,
        refused_as="staff_must_be_you",
        built=Built.BOTH,
    ),
    Row(
        Permission.PROMOTE_PLANT,
        "Promote a plant to the Portfolio, assign its SKU",
        REVIEWERS,
        built=Built.BOTH,
    ),
    Row(
        Permission.PLANT_LIFECYCLE,
        "Demote / retire / bring back / void a plant",
        ADMIN_ONLY,
        built=Built.BOTH,
    ),
    Row(
        Permission.RECLASSIFY_GENUS,
        "Reclassify a plant's genus (new SKU)",
        ADMIN_ONLY,
        built=Built.SERVICES,
    ),
    Row(Permission.VIEW_PLANTS, "View and search plants", EVERY_ROLE, built=Built.BOTH),
    Row(
        Permission.EDIT_PLANT_NOTES,
        "Change a plant's notes, source note and source",
        WORKERS,
        built=Built.SERVICES,
    ),
    Row(
        Permission.CORRECT_PLANT_NAME,
        "Correct a plant's name",
        ADMIN_ONLY,
        built=Built.SERVICES,
    ),
    Row(
        Permission.FIX_OWN_PLANT,
        "Change a plant they registered, within 10 minutes",
        WORKERS,
        narrowed_by="plant_fix_too_late",
        built=Built.SERVICES,
    ),
    Row(
        Permission.CORRECT_BATCH_CONTAINER,
        "Change any batch's container type, any time",
        REVIEWERS,
        built=Built.SERVICES,
    ),
    Row(
        Permission.FIX_OWN_BATCH_CONTAINER,
        "Change the container of a batch they saved, within 10 minutes",
        WORKERS,
        narrowed_by="batch_container_too_late",
        built=Built.BOTH,
    ),
    Row(
        Permission.RESERVE,
        "Reserve plants and release reservations",
        REVIEWERS,
        built=Built.BOTH,
    ),
    Row(
        Permission.ZOHO_LINK,
        "Complete the Zoho link (vendor, zoho_ref)",
        ADMIN_ONLY,
    ),
    Row(
        Permission.EDIT_REFERENCE_LISTS,
        "Edit reference lists",
        ADMIN_ONLY,
        built=Built.SERVICES,
    ),
    Row(
        Permission.EDIT_MEDIA,
        (
            "Edit media recipes and their in-use dates; add media codes, components"
            " and units; post comments"
        ),
        WORKERS,
        built=Built.BOTH,
    ),
    Row(Permission.VIEW_MEDIA, "View media and recipes", EVERY_ROLE, built=Built.PAGES),
    Row(
        Permission.SEE_ZOHO_REFS,
        "See Zoho references",
        ADMIN_ONLY,
        built=Built.PAGES,
    ),
    Row(
        Permission.SEE_EMPTY_BATCHES,
        "See batches that are empty but open",
        REVIEWERS,
        built=Built.PAGES,
    ),
    Row(Permission.VIEW_DASHBOARDS, "View dashboards", EVERY_ROLE, built=Built.BOTH),
    Row(
        Permission.VIEW_STAFF_CONTAMINATION,
        "See contamination figures for every staff member",
        REVIEWERS,
        built=Built.SERVICES,
    ),
    Row(
        Permission.VIEW_OWN_STAFF_CONTAMINATION,
        "See their own contamination and output figures",
        WORKERS,
        built=Built.SERVICES,
    ),
    Row(
        Permission.MANAGE_USERS,
        "Manage users and give roles",
        ADMIN_ONLY,
        built=Built.BOTH,
    ),
    Row(
        Permission.OWN_ACCOUNT,
        "Home, log in, log out, change own password",
        EVERY_ROLE | {None},
        built=Built.PAGES,
    ),
)


@dataclass(frozen=True)
class Standing:
    """A person as the checks see them, read from the database now (§4.1)."""

    user_id: int | None
    is_active: bool
    role: Role | None


class NotAllowed(PermissionDenied):
    """Refused by role or account state: always a 403, never a page message.

    A `PermissionDenied`, not a `Refused`, so a view's `except Refused` can't
    catch it (§4.1). Carries `rule` and `message` like a refusal.
    """

    def __init__(self, rule: str) -> None:
        self.rule = rule
        self.message = message_for(rule)
        super().__init__(self.message)


_ROWS: dict[Permission, Row] = {row.permission: row for row in MATRIX}


def row_of(permission: Permission) -> Row:
    """The matrix row for `permission`."""
    return _ROWS[permission]


def may(role: Role | None, permission: Permission) -> bool:
    """True when the matrix allows `role` the row's action."""
    return role in row_of(permission).allowed


def role_named(name: str | None) -> Role | None:
    """The `Role` for a group name; None for no group or an unknown one."""
    try:
        return Role(name) if name else None
    except ValueError:
        return None


def standing(user: User | AnonymousUser) -> Standing:
    """Active flag and role, read from the database now (one query)."""
    if user.pk is None:
        return Standing(None, False, None)
    found = User.objects.filter(pk=user.pk).values_list("is_active", "groups__name")
    row = found.first()
    if row is None:
        return Standing(user.pk, False, None)
    return Standing(user.pk, row[0], role_named(row[1]))


def require(user: User | AnonymousUser, permission: Permission) -> Standing:
    """The person's standing, or `NotAllowed`: account_not_active / role_not_allowed."""
    current = standing(user)
    if not current.is_active:
        raise NotAllowed("account_not_active")
    if not may(current.role, permission):
        raise NotAllowed("role_not_allowed")
    return current


def allowed_for(permission: Permission) -> Callable[[View], View]:
    """Label a view with its matrix row (`view.cucumber_permission`, §3.1)."""

    def label(view: View) -> View:
        view.cucumber_permission = permission  # type: ignore[attr-defined]
        return view

    return label
