"""Refusals: why a save was turned down, by rule name (U0.2 design §7.1).

Database refusals and service guards both carry a stable rule name. The
service looks the name up in design §7.1 for the message staff see. The
messages are marked with `gettext_noop` (so `makemessages` finds them) and
translated by `message_for`, when a refusal is raised (U0.10a §10.4, AC26).
"""

import logging
from collections.abc import Iterator, Sequence
from contextlib import contextmanager

import psycopg
from django.core.exceptions import PermissionDenied
from django.db import DatabaseError, IntegrityError
from django.utils.translation import gettext, gettext_noop

from cucumber.references.lists import EDITABLE_TABLES, LIST_RULES, Change, ListName

logger = logging.getLogger(__name__)

# Shown for every rule marked "Internal" in design §7.1, and any unknown name.
INTERNAL_MESSAGE = gettext_noop(
    "Something went wrong; nothing was saved. Please tell the Admin."
)

# The name a refusal has when the database gives none.
UNNAMED_RULE = "unnamed"

# Design §7.1: every rule staff can meet. Any name not here is Internal.
MESSAGES: dict[str, str] = {
    # Plants
    "plant_portfolio_needs_sku": gettext_noop("A Portfolio plant needs an SKU."),
    "plant_sku_format": gettext_noop(
        "An SKU is 3 capital letters and 3 or more digits, e.g. PHL005."
    ),
    "plant_sku_matches_genus": gettext_noop(
        "The SKU's first 3 letters must match the plant's genus."
    ),
    "plant_source_required": gettext_noop("Choose where the plant came from."),
    "plant_vendor_only_if_purchased": gettext_noop(
        "Vendor and Zoho reference apply only to purchased plants."
    ),
    "plant_min_saleable_positive": gettext_noop(
        "Minimum saleable quantity must be at least 1."
    ),
    "plant_name_valid": gettext_noop('Enter a plant name, without "?" marks.'),
    "plant_name_unique_in_genus": gettext_noop(
        "A plant with this name already exists in this genus."
    ),
    # U1.1 (design §9)
    "plant_name_too_long": gettext_noop("Keep the name to 200 characters or fewer."),
    "plant_name_chars": gettext_noop(
        "This name has a hidden or control character. Remove it and try again."
    ),
    "plant_name_starts_with_genus": gettext_noop(
        "The genus is shown in front of the name already."
    ),
    "plant_name_is_the_genus": gettext_noop("Type the name without the genus."),
    "plant_name_taken": gettext_noop("{label} {name} already has this name."),
    "plant_name_taken_retired": gettext_noop(
        "{label} {name} already has this name. Ask the Admin to bring it back."
    ),
    "plant_note_too_long": gettext_noop("Keep this to 1000 characters or fewer."),
    "plant_note_chars": gettext_noop(
        "This name has a hidden or control character. Remove it and try again."
    ),
    "plant_fix_too_late": gettext_noop(
        "The 10 minutes to change this have passed. Ask the Admin."
    ),
    # U1.2 (design §8)
    "status_note_required": gettext_noop("Say why."),
    "status_note_chars": gettext_noop(
        "This note has a hidden or control character. Remove it and try again."
    ),
    "plant_changed_meanwhile": gettext_noop(
        "This plant is now {status}. Reload to see it."
    ),
    "plant_move_not_open": gettext_noop("A {status} plant can't be {move}."),
    "plant_needs_intake": gettext_noop(
        "A Candidate becomes Collection at its first Intake."
        " It can't be promoted before that."
    ),
    "plant_needs_source": gettext_noop(
        "This plant has no source: set it on the Correct page first."
    ),
    "plant_has_open_batch": gettext_noop(
        "Batch {batch} is still open. Close or void it first."
    ),
    "plant_has_batches": gettext_noop(
        "This plant has batches, so it can't be voided. Retire it instead."
    ),
    # Batches
    "batch_lab_needs_stage": gettext_noop("Batches in the Lab need a stage."),
    "batch_count_not_negative": gettext_noop(
        "This would take the batch below zero. Check the numbers."
    ),
    "batch_closed_needs_zero": gettext_noop(
        "A batch can only be closed or voided when it has 0 units."
    ),
    # U1.3 (design §8)
    "start_qty_range": gettext_noop("Start with 1 to 10,000,000."),
    "batch_count_unit_valid": gettext_noop("Choose what this batch counts."),
    "batch_count_unit_retired": gettext_noop(
        "New batches no longer count in mg. Count the seeds one by one, "
        "or use vessels if they are too small to count."
    ),
    "batch_estimate_vessel_only": gettext_noop(
        "Plants per vessel is only for batches counted in vessels, from 1 to 10,000."
    ),
    # U1.11 (design §9)
    "batch_container_too_late": gettext_noop(
        "The 10 minutes to change this have passed. Ask a Supervisor or the Admin."
    ),
    "batch_container_voided": gettext_noop(
        "This batch is voided, so its container can't be changed."
    ),
    "batch_container_unchanged": gettext_noop("This batch is already in {container}."),
    "batch_container_changed": gettext_noop(
        "This batch was changed by someone else. Check again."
    ),
    "batch_seed_lot_unit": gettext_noop("A seed lot at S0 counts in seeds or vessels."),
    "batch_count_unit_fixed": gettext_noop(
        "A batch's count unit never changes. Move the stock into a new batch instead."
    ),
    "batch_seed_stage_fixed": gettext_noop(
        "A seed lot stays at S0. Seedlings go into a new batch."
    ),
    "plant_takes_no_batch": gettext_noop(
        "{plant} is {status}, so it can't have an open batch. Bring it back first."
    ),
    "batch_plant_needs_source": gettext_noop(
        "Say where {plant} came from on its Correct page first. A Candidate"
        " becomes Collection at its first batch."
    ),
    "split_more_than_left": gettext_noop("Only {n} left."),
    # U1.4a (design §6)
    "log_qty_range": gettext_noop("Enter a whole number, {least} or more."),
    "log_more_than_left": gettext_noop("Only {n} left."),
    "sale_channel_required": gettext_noop("Choose a channel."),
    "event_sale_channel": gettext_noop("Choose a channel."),
    "sale_order_id_valid": gettext_noop(
        "Order ID: 1 to 60 characters, no space at either end."
    ),
    "event_order_id_valid": gettext_noop(
        "Order ID: 1 to 60 characters, no space at either end."
    ),
    "event_sale_order_id": gettext_noop(
        "A sale has a channel and an order ID, and no reason."
    ),
    "event_sale_no_reason": gettext_noop(
        "A sale has a channel and an order ID, and no reason."
    ),
    "split_note_chars": gettext_noop(
        "This note has a hidden or control character. Remove it and try again."
    ),
    "note_reserved_start": gettext_noop(
        "A note can't start with 'V2 '. That start is kept for imported history."
    ),
    "batch_still_has": gettext_noop(
        "This batch still has {count}. It can be closed only at 0."
    ),
    # U1.5 (design §6)
    "subculture_lab_only": gettext_noop("Only a batch in the Lab can be subcultured."),
    "batch_quarantined": gettext_noop("This batch is in quarantine. Release it first."),
    "subculture_children_range": gettext_noop("Make 1 to 20 new batches."),
    "subculture_none_used": gettext_noop(
        "Every unit taken is contaminated, so none are left to subculture."
        " Log a Contamination or Quarantine instead."
    ),
    # U5.11 (design §6)
    "subculture_none_taken": gettext_noop(
        "No units were taken, so none can be contaminated. Leave this empty, or"
        " log a Contamination or Quarantine on the batch."
    ),
    "subculture_nothing_to_cut": gettext_noop(
        "The batch would hold nothing when cuttings were taken from it."
    ),
    "subculture_needs_medium": gettext_noop("Choose a medium."),
    "subculture_child_unit": gettext_noop("New batches count plants or vessels."),
    "subculture_child_not_seed": gettext_noop(
        "New batches can't start at S0. Choose the stage they go into."
    ),
    "release_not_quarantined": gettext_noop("This batch isn't in quarantine."),
    "quarantine_already": gettext_noop("This batch is already in quarantine."),
    # U1.6 (design §6)
    "stage_change_needs_stage": gettext_noop("Choose the new stage."),
    "stage_change_same": gettext_noop("The batch is already at {stage}."),
    "stage_change_not_seed": gettext_noop(
        "A batch can't go back to S0. Seed lots start on the Start page."
    ),
    "transfer_same_batch": gettext_noop("Choose another batch than this one."),
    "transfer_destination_quarantined": gettext_noop(
        "That batch is in quarantine. Choose another or a new batch."
    ),
    "destination_not_listed": gettext_noop("Choose one of the batches listed."),
    "transfer_other_plant": gettext_noop("That batch is another plant."),
    "transfer_other_unit": gettext_noop(
        "That batch counts {theirs}; this one counts {ours}."
        " Only plants and vessels can move into each other."
    ),
    "transfer_unit_fields_unused": gettext_noop(
        "Counts, Container type and the in-number are only for plants and"
        " vessels moving into each other."
    ),
    "transfer_fix_across_units": gettext_noop(
        "This transfer changed the count unit. Void it and enter it again."
    ),
    "transfer_same_place": gettext_noop(
        "A transfer moves units to the other place. To keep units apart here,"
        " use Split."
    ),
    "transfer_seed_lot": gettext_noop(
        "A seed lot moves only into another seed lot at S0."
    ),
    "transfer_before_destination": gettext_noop(
        "That batch has entries after this date. Choose a later date or a new batch."
    ),
    "transfer_needs_stage": gettext_noop("Choose the new batch's stage."),
    "batch_needs_medium": gettext_noop(
        "A new batch in the Lab before P4 needs a medium."
    ),
    # U1.7 (design §6)
    "batch_blank_stage_collection_only": gettext_noop(
        "Only a Collection plant's batch at the Nursery may have no stage."
        " Choose a stage."
    ),
    "count_sheet_empty": gettext_noop("Type at least one count."),
    "count_sheet_too_long": gettext_noop("A count sheet holds at most 300 batches."),
    "count_before_start": gettext_noop(
        "The batch was started after this date or time."
    ),
    "count_sheet_bad_row": gettext_noop(
        "This sheet has a row that isn't a batch. Open the sheet again."
    ),
    # Not rules: the words a count sheet's row refusal is made of (F4).
    "count_row": gettext_noop("{batch}: {words}"),
    "batch_voided": gettext_noop("This batch is voided. Nothing can be logged on it."),
    # Events and reviews
    "event_qty_not_negative": gettext_noop("Quantities can't be negative."),
    "event_counted_not_negative": gettext_noop("A count can't be negative."),
    "event_reason_required": gettext_noop("Choose a reason."),
    "event_not_in_future": gettext_noop("The date can't be in the future."),
    "event_within_7_days": gettext_noop(
        "You can pick a date up to 7 days back. For older work, log it today with"
        " the real date in the note; a reviewer will fix the date."
    ),
    "event_void_once": gettext_noop("This entry has already been voided."),
    "event_review_once": gettext_noop("This entry has already been reviewed."),
    "operations_pkey": gettext_noop("Already saved."),
    # Service guards (U0.2b)
    "batch_not_open": gettext_noop(
        "This batch is closed. Only voiding its Close can be logged on it."
    ),
    "void_has_later_events": gettext_noop(
        "Void the later entries on the batches this made first."
    ),
    "void_of_void": gettext_noop(
        "A void can't be voided. Log the entry again instead."
    ),
    "split_needs_note": gettext_noop("Say why these units are split off."),
    "review_not_allowed": gettext_noop(
        "You can't review this entry; it waits for another reviewer."
    ),
    # U1.8: the review page. One generic refusal for an entry that doesn't exist
    # and one the reviewer may not check, so it never confirms which (S-1, S-2).
    "review_item_unknown": gettext_noop(
        "That entry can't be checked. Nothing was saved."
    ),
    "review_too_many": gettext_noop("Mark at most 25 entries at a time."),
    "split_qty_positive": gettext_noop("Split off at least 1 unit."),
    "staff_not_active": gettext_noop(
        "Choose an active staff member for who did the work."
    ),
    "plant_same_genus": gettext_noop("The plant is already in this genus."),
    "event_not_correctable": gettext_noop(
        "This entry can't be corrected. To fix a correction, void it and"
        " correct the entry again."
    ),
    "event_not_found": gettext_noop("This entry doesn't exist."),
    "correction_no_change": gettext_noop("Change at least one value."),
    "event_correction_keeps_shape": gettext_noop(
        "A correction can't change what kind of entry this is."
        " Void it and log the right entry instead."
    ),
    # Staff accounts (U0.5 design §7.1)
    "account_email_taken": gettext_noop("Another account already uses this email."),
    "account_email_invalid": gettext_noop(
        "Enter a whole email address, like name@example.com."
    ),
    "account_cannot_deactivate_self": gettext_noop(
        "You can't deactivate your own account."
    ),
    "account_cannot_reset_self": gettext_noop(
        "Change your own password on the Password page."
    ),
    "account_last_admin": gettext_noop("At least one Admin must stay active."),
    "password_same_as_temporary": gettext_noop(
        "Choose a password different from the one you were given."
    ),
    # Roles and permissions (U0.6 design §4.4)
    "role_not_allowed": gettext_noop("Your role can't do this."),
    "account_not_active": gettext_noop(
        "Your account is switched off. Nothing was saved."
    ),
    "staff_must_be_you": gettext_noop(
        "You can log only work you did. A Supervisor can log it for someone else."
    ),
    "fix_own_entry": gettext_noop(
        "Another reviewer must fix an entry you did or saved."
    ),
    "undo_not_yours": gettext_noop(
        "You can undo only entries you did or saved. A reviewer fixes the others."
    ),
    "undo_too_late": gettext_noop(
        "Undo works for 10 minutes after saving. Ask a reviewer to fix this entry."
    ),
    "account_cannot_change_own_role": gettext_noop("You can't change your own role."),
    "account_name_too_long": gettext_noop("A name can be at most 150 characters."),
    "account_role_required": gettext_noop("Choose a role."),
    # Audit trail (U0.7 design §6)
    "reason_required": gettext_noop("Choose a reason."),
    "reason_wrong_list": gettext_noop(
        "That reason doesn't fit this change. Choose another."
    ),
    "reason_note_too_long": gettext_noop("The note can be at most 500 characters."),
    "audit_actor_required": gettext_noop(
        "This change can't be saved because it doesn't say who made it."
    ),
    "account_anonymised": gettext_noop(
        "{name}'s details were removed (PDPA), so the account can't be"
        " switched back on."
    ),
    "account_is_system": gettext_noop("The System account can't be changed."),
    # Reservations (U5.7 design §6)
    "reservation_qty_range": gettext_noop("Enter a whole number, 1 or more."),
    "reservation_exists": gettext_noop(
        "This order already has plants of this kind reserved. Release them first."
    ),
    "reservation_plant_closed": gettext_noop("This plant takes no new reservations."),
    "release_more_than_open": gettext_noop("Only {n} still reserved."),
    "release_reason_required": gettext_noop("Choose a reason."),
    "sale_already_recorded": gettext_noop(
        "This order already has a sale from this batch. A Supervisor can"
        " correct that sale's quantity,"
        " then release anything still reserved."
    ),
    # IDs (U0.8 design §7)
    "genera_code_not_id_prefix": gettext_noop(
        "PLT, BAT and EVT start other IDs. Choose another genus code."
    ),
    # Not a refusal: `look_up` returns None and the page shows this (§3.3).
    "id_not_found": gettext_noop("No plant, batch or event has that ID."),
    # Reference lists (U0.9 design §7)
    "list_fixed": gettext_noop(
        "Event actions and count units can't be changed. That needs a release."
    ),
    "stages_order_fixed": gettext_noop(
        "Stages can't be added or moved in the order here. That needs a release."
    ),
    # U2.2: the days between subcultures; the database check is the backstop.
    "stages_subculture_days_positive": gettext_noop(
        "Days between subcultures must be a whole number from 1 to 365."
    ),
    "locations_fixed": gettext_noop(
        "Lab and Nursery are fixed. You can change their labels only."
    ),
    "stages_active_needs_sort_order": gettext_noop(
        "A reserved stage can't be switched on here. That needs a release."
    ),
    "media_codes_code_format": gettext_noop(
        "A media code is a capital letter and 2 to 9 more capitals or digits,"
        " e.g. M001."
    ),
    "genera_code_format": gettext_noop("A genus code is 3 capital letters, e.g. PHL."),
    "container_types_code_format": gettext_noop(
        "A container type code is small letters, digits and _, starting with a"
        " letter, e.g. magenta_box."
    ),
    "sale_channels_code_format": gettext_noop(
        "A sale channel code is small letters, digits and _, starting with a"
        " letter, e.g. shopify."
    ),
    # U3.4a: a media item's key is made from its name (F7); this is the safety net.
    "media_components_label_off": gettext_noop(
        "That name is on the list but switched off. Ask an Admin to switch it on."
    ),
    "media_components_code_format": gettext_noop(
        "A media item code is small letters, digits and _, starting with a letter."
    ),
    "media_units_label_off": gettext_noop(
        "That name is on the list but switched off. Ask an Admin to switch it on."
    ),
    "media_units_code_format": gettext_noop(
        "A media item code is small letters, digits and _, starting with a letter."
    ),
    # U3.4a design §6: the recipe rules.
    "recipe_reason_missing": gettext_noop("Say why you are changing the recipe."),
    "recipe_reason_too_long": gettext_noop(
        "The reason is too long (500 characters at most)."
    ),
    "recipe_note_too_long": gettext_noop(
        "The note is too long (1000 characters at most)."
    ),
    "recipe_base_too_long": gettext_noop(
        "The base medium is too long (100 characters at most)."
    ),
    "recipe_text_chars": gettext_noop("That text has a character that can't be saved."),
    "recipe_empty": gettext_noop("Add a base medium or at least one component."),
    "recipe_too_many_lines": gettext_noop("A recipe can have 30 rows at most."),
    "recipe_line_incomplete": gettext_noop(
        "Each row needs a component, an amount and a unit."
    ),
    "recipe_amount_invalid": gettext_noop(
        "The amount must be a number above 0 and up to 999,999, with up to 4 decimals."
    ),
    "recipe_component_repeated": gettext_noop(
        "That component is listed twice. Use one row."
    ),
    "recipe_ph_invalid": gettext_noop(
        "Target pH must be between 0 and 14, with one decimal."
    ),
    "recipe_item_off": gettext_noop(
        "That component or unit is switched off. Pick another, or ask an Admin."
    ),
    "recipe_nothing_changed": gettext_noop(
        "Nothing has changed from the current recipe. Nothing was saved."
    ),
    "recipe_changed_meanwhile": gettext_noop(
        "Someone saved a new version while you were editing. Nothing was saved."
        " Look at the new version, then change it again."
    ),
    "media_code_off": gettext_noop(
        "That medium is switched off. Ask an Admin to switch it on first."
    ),
    # U3.4b design §6: the in-use date and comments.
    "recipe_in_use_invalid": gettext_noop("Enter the date as day, month and year."),
    "recipe_in_use_too_early": gettext_noop(
        "The in-use date can be from {earliest} to today."
    ),
    "recipe_in_use_future": gettext_noop("The in-use date can't be after today."),
    "media_recipe_versions_in_use_window": gettext_noop(
        "The in-use date can be in the last 7 days, and not after today."
    ),
    "media_recipe_versions_in_use_order": gettext_noop(
        "The in-use date can't be before the current version's date."
    ),
    "comment_blank": gettext_noop("Write something before posting."),
    "comment_too_long": gettext_noop("A comment can be 2000 characters at most."),
    "comment_text_chars": gettext_noop(
        "That text has a character that can't be saved."
    ),
    "comment_too_fast": gettext_noop(
        "You have posted a lot in the last minute. Wait a moment and try again."
    ),
    "comment_busy": gettext_noop(
        "Someone is saving this recipe right now. Try again in a moment."
    ),
    "media_comments_body_valid": gettext_noop(
        "A comment needs some text, 2000 characters at most."
    ),
    "genera_name_unique": gettext_noop("Another genus already has that name."),
    "list_item_unknown": gettext_noop("That choice isn't on the list. Choose another."),
    "list_item_inactive": gettext_noop("That choice is switched off. Choose another."),
    # Built from the lists, so a new list can't miss its message (§7).
    **{
        f"{rules.name.value}_pkey": gettext_noop("That code is already on the list.")
        for rules in LIST_RULES.values()
        if Change.ADD in rules.allowed
    },
    **{
        f"{table}_label_valid": gettext_noop("Enter a label of up to 100 characters.")
        for table in EDITABLE_TABLES
        if table != ListName.GENERA.value
    },
    "genera_name_valid": gettext_noop("Enter a genus name of up to 100 characters."),
    # U0.10b design §5, §6 (AC33)
    **{
        f"{table}_label_chars": gettext_noop(
            "This label has a hidden or control character. Remove it and try again."
        )
        for table in EDITABLE_TABLES
    },
    **{
        f"{table}_label_unique": gettext_noop(
            "Another item in this list already has this label."
        )
        for table in EDITABLE_TABLES
        if table != ListName.GENERA.value
    },
}

# A programming error, not a person's: logged in full as well (design §6).
NOBODY_NAMED = "audit_actor_required"


class Refused(Exception):
    """A save was refused; nothing was written.

    `rule` is the §7.1 name. `event_ids` lists the events the refusal is
    about, when there are any (e.g. the later events that block a void).
    `row` is the index of the recipe row it is about, when it is about one.
    """

    def __init__(
        self,
        rule: str,
        message: str,
        event_ids: Sequence[int] = (),
        row: int | None = None,
    ) -> None:
        # Only the message: a printed refusal never shows the rule name.
        super().__init__(message)
        self.rule = rule
        self.message = message
        self.event_ids = tuple(event_ids)
        self.row = row


class PageRefused(PermissionDenied):
    """A 403 Cucumber has already logged in its one line (U0.10a §9.2, AC17).

    `RoleRequired` raises it after its `page refused` or `page has no
    permission` line, so the 403 handler doesn't log the refusal again.
    """


def message_for(rule: str) -> str:
    """The message staff see for `rule` (design §7.1), translated; Internal if
    not listed."""
    return gettext(MESSAGES.get(rule, INTERNAL_MESSAGE))


def refuse(rule: str, event_ids: Sequence[int] = ()) -> Refused:
    """A `Refused` for `rule`, with its §7.1 message; the caller raises it."""
    return Refused(rule, message_for(rule), event_ids)


def said(rule: str, **words: object) -> Refused:
    """A refusal whose words have blanks to fill."""
    return Refused(rule, message_for(rule).format(**words))


def rule_of(error: DatabaseError) -> str:
    """The constraint, index or trigger name the database refused with.

    Triggers report theirs with `RAISE … USING CONSTRAINT` (design §7.1).
    """
    cause = error.__cause__
    if isinstance(cause, psycopg.Error) and cause.diag.constraint_name:
        return cause.diag.constraint_name
    return UNNAMED_RULE


@contextmanager
def database_refusals() -> Iterator[None]:
    """Turn a database refusal inside into `Refused`, by its rule name.

    Wrap the whole `transaction.atomic()` block: Django's one-column foreign
    keys are deferred and refuse only at commit (design §3.4). A refusal with
    the Internal message is logged in full for the Admin.

    A refusal is an integrity error or any error naming a rule. Anything
    else (a lost connection, a deadlock, a bug) goes on as it is: at COMMIT
    the save may have gone through, so "nothing was saved" would be wrong.
    """
    try:
        yield
    except DatabaseError as error:
        rule = rule_of(error)
        if rule == UNNAMED_RULE and not isinstance(error, IntegrityError):
            raise
        if rule not in MESSAGES:
            logger.exception("Save refused by the database (%s)", rule)
        elif rule == NOBODY_NAMED:
            logger.error("Save refused: no person named for the trail: %s", error)
        raise refuse(rule) from error
