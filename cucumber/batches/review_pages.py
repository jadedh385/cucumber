"""What the review page shows (U1.8 §5.3). Presentation only: the words of an
item and of the done message. No rule lives here; the queue is in
`events/reviews.py`.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from urllib.parse import urlencode

from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy, ngettext

from cucumber.batches.pages import (
    done_by_text,
    name_of,
    quantity_text,
    week_of,
)
from cucumber.core.dates import BANGKOK
from cucumber.events.models import Action, Event
from cucumber.events.projection import count_differences
from cucumber.events.reviews import (
    DATED_BEFORE_COUNT,
    ENTERED_LATE,
    REVIEW_MAX_ITEMS,
    QueueItem,
    Reviewed,
)

SHORT_DAY = "D j M"  # Mon 10 Nov, in the page's language
FLAG_WORDS = {
    ENTERED_LATE: gettext_lazy("Entered late"),
    DATED_BEFORE_COUNT: gettext_lazy("Dated before a count"),
}
PAGE_SIZE = REVIEW_MAX_ITEMS


@dataclass(frozen=True)
class ReviewRow:
    """One item as the page draws it."""

    operation_id: str
    when: str
    action: str
    batches: str
    quantity: str
    who: str
    flags: tuple[str, ...]
    voids: str  # a Void's "voids PHL004 · B001 Out of 12 Nov", else ""
    reason: str
    event_urls: tuple[str, ...]
    correct_url: str  # "" when this item has no Correct link


def day_text(event: Event) -> str:
    return date_format(timezone.localtime(event.occurred_at, BANGKOK), SHORT_DAY)


def entry_name(events: Sequence[Event]) -> str:
    """`PHL004 · B003 Out`: what an item is, for a message that names it."""
    names = dict.fromkeys(name_of(event.batch) for event in events)
    return f"{', '.join(names)} {Action(events[0].action).label}"


def voids_text(event: Event) -> str:
    target = event.voids_event
    if target is None:
        return ""
    return _("voids %(entry)s") % {
        "entry": f"{name_of(target.batch)} {Action(target.action).label}"
        f" of {date_format(timezone.localtime(target.occurred_at, BANGKOK), 'j M')}"
    }


def differences_of(by_batch: dict[int, list]) -> dict[int, int]:  # type: ignore[type-arg]
    """Each count's difference from the total before it, across the page's batches."""
    return {
        event_id: difference
        for effective in by_batch.values()
        for event_id, difference in count_differences(effective).items()
    }


def row_of(
    item: QueueItem,
    differences: dict[int, int],
    back: str,
    can_correct: bool,
) -> ReviewRow:
    """`back` is the queue's own query string, so Correct can return to it."""
    first = item.events[0]
    batch = first.batch
    correct = (
        reverse("event_correct", args=[first.pk]) + "?" + urlencode({"back": back})
    )
    return ReviewRow(
        operation_id=str(item.operation_id),
        when=f"{day_text(first)} · {week_of(first.occurred_at)}",
        action=str(Action(first.action).label),
        batches=", ".join(dict.fromkeys(name_of(e.batch) for e in item.events)),
        quantity=" · ".join(
            q
            for q in (
                quantity_text(e, e.batch.count_unit, differences)
                for e in item.events
                if e.batch_id == batch.pk
            )
            if q
        )
        or "—",
        who=done_by_text(first),
        flags=tuple(str(FLAG_WORDS[flag]) for flag in sorted(item.flags)),
        voids=voids_text(first),
        reason=first.reason.label if first.reason else "",
        event_urls=tuple(reverse("event", args=[e.pk]) for e in item.events),
        correct_url=correct if can_correct and len(item.events) == 1 else "",
    )


def last_page(matching: int) -> int:
    return max(1, math.ceil(matching / PAGE_SIZE))


def counts_text(matching: int, waiting: int) -> str:
    return _("%(matching)d match · %(waiting)d waiting") % {
        "matching": matching,
        "waiting": waiting,
    }


def done_text(done: Reviewed, names: dict[str, str]) -> str:
    """`12 checked. Already checked: PHL004 · B003 Out. Voided, nothing to check: …`"""
    parts = []
    if done.saved:
        parts.append(
            ngettext("%(n)d checked.", "%(n)d checked.", len(done.saved))
            % {"n": len(done.saved)}
        )
    for label, ids in (
        (_("Already checked: %(items)s."), done.already),
        (_("Voided, nothing to check: %(items)s."), done.voided),
    ):
        if ids:
            parts.append(label % {"items": ", ".join(names[str(i)] for i in ids)})
    return " ".join(parts)
