"""What the U1.4b page tests share (design §5, §9): pages, forms, words.

Contracts G2 fixed (where §5 left them open):

- Pages `/events/<id>/`, `/events/<id>/void/`, `/events/<id>/correct/`.
- Void posts `reason_code`, `note`, `operation_id`, `step`. Correct posts
  `reason_code`, `qty` (the one quantity field, whatever the entry is), `date`,
  `stage` (a Start's own Intake with a stage), `note`, `operation_id`, `step`.
  A field not posted is "keep it as it is" (the date included).
- "Done by" is the field `staff_id`; empty is "Me".
- A Close, a Void, a Correction or an already voided entry has **no Correct
  page**: its URL is a 404. A Void row has no Void page either.
- A refusal is 200 with the page, or 422 with the form for htmx, under its
  field; a role not allowed gets the 403 page (as the log pages).
"""

import uuid
from datetime import timedelta

from django.contrib.auth.models import User
from django.test import Client

from cucumber.accounts.tests.helpers import Response
from cucumber.batches.tests.test_batch_pages import client_of, words
from cucumber.core.refusals import MESSAGES
from cucumber.events.models import Event
from cucumber.events.tests.test_event_permissions import saved_ago

VOID_REASON = "void_wrong_batch"
FIX_REASON = "correction_wrong_quantity"
DATE_REASON = "correction_wrong_date"
ELEVEN_MINUTES = timedelta(minutes=11)
MINUS = "−"  # U+2212, the design's sign


def event_page(event: int, action: str = "") -> str:
    return f"/events/{event}/" + (f"{action}/" if action else "")


def void_form(**overrides: object) -> dict[str, object]:
    return {
        "operation_id": str(uuid.uuid4()),
        "step": "save",
        "reason_code": VOID_REASON,
        "note": "",
        **overrides,
    }


def correct_form(qty: object, **overrides: object) -> dict[str, object]:
    return {
        "operation_id": str(uuid.uuid4()),
        "step": "save",
        "reason_code": FIX_REASON,
        "qty": str(qty),
        "note": "",
        **overrides,
    }


def said(response: Response, rule: str) -> bool:
    """The refusal's words are on the page."""
    return MESSAGES[rule] in words(response)


def aged(event: int) -> None:
    """The operation was saved eleven minutes ago: past the Undo window."""
    saved_ago(event, ELEVEN_MINUTES)


def client(who: User) -> Client:
    return client_of(who)


def written() -> tuple[int, int]:
    """Events and operations: unchanged means nothing was saved."""
    from cucumber.events.models import Operation

    return Event.objects.count(), Operation.objects.count()
