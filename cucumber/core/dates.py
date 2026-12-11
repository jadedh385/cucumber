"""Bangkok dates and weeks, in one place (U0.10a §7.5, AC10).

The day is always Bangkok's, the zone the database rule `event_within_7_days`
hard-codes, whatever `TIME_ZONE` says. `events/models.py`, the guards and
the audit command import the zone and the window from here.
"""

from datetime import date, timedelta
from zoneinfo import ZoneInfo

from django.utils import timezone

BANGKOK = ZoneInfo("Asia/Bangkok")
ENTRY_WINDOW_DAYS = 7  # Q5: how far back staff may date an entry


def bangkok_today() -> date:
    """Today's date in Bangkok."""
    return timezone.now().astimezone(BANGKOK).date()


def day_words(day: date) -> str:
    """A date as the media pages write it: `24 Nov 2026`."""
    return f"{day.day} {day:%b %Y}"


def iso_week(day: date) -> str:
    """The ISO 8601 week of `day`: `2026-W44` (SOP §4: worked out, never stored)."""
    return day.strftime("%G-W%V")


def week_words(day: date) -> str:
    """The week of `day` as pages write it: `26 JUL Week 1`. Weeks run Monday
    to Sunday and belong to the month holding their Thursday."""
    thursday = day + timedelta(days=4 - day.isoweekday())
    month = f"{thursday:%y %b}".upper()
    return f"{month} Week {(thursday.day - 1) // 7 + 1}"


def week_key_words(key: str) -> str:
    """`week_words` for an `iso_week` key."""
    year, week = key.split("-W")
    return week_words(date.fromisocalendar(int(year), int(week), 1))
