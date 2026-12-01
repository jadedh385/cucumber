"""Comments on a medium (U3.4b design §4.2, AC11–AC13).

Workers post; everyone who can see media reads them, newest first. A comment
is never changed or deleted: the database refuses it. The version current
when it was posted, and its time, are set by the database (F10).
"""

from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import cast

from django.contrib.auth.models import User
from django.core.paginator import Page, Paginator
from django.db import OperationalError, connection

from cucumber.accounts.permissions import Permission, require
from cucumber.core.audit import audited
from cucumber.core.busy import busy_limit
from cucumber.core.expressions import TransactionNow
from cucumber.core.refusals import database_refusals, refuse
from cucumber.media.models import COMMENT_BODY_MAX, MediaComment
from cucumber.media.reading import staff_name
from cucumber.references.labels import checked_text
from cucumber.references.lists import ListName
from cucumber.references.services import locked

COMMENT_MAX = COMMENT_BODY_MAX  # characters
COMMENTS_PER_MINUTE = 10  # per person (security review)
COMMENTS_PAGE = 50  # the full list, a page
COMMENTS_ON_MEDIUM = 20  # the newest, on the medium's own page
LOCK_WAIT = "SET LOCAL lock_timeout = '5s'"  # a post never queues long behind a save
PERSON_LOCK = "SELECT pg_advisory_xact_lock(hashtext('media_comments'), %s)"


@dataclass(frozen=True)
class CommentShown:
    id: int
    body: str
    posted_at: datetime
    posted_by: str  # the staff name; "Former staff #12" once anonymised (AC13)
    version_no: int | None  # None: the code had no recipe yet


def post_comment(by: User, media_code: str, body: str) -> int:
    """Post `body` on `media_code`; the new comment's id (AC11)."""
    require(by, Permission.EDIT_MEDIA)
    text = checked_text(
        body,
        max_length=COMMENT_MAX,
        too_long="comment_too_long",
        hidden="comment_text_chars",
        newlines=True,
    )
    if not text:
        raise refuse("comment_blank")
    with busy_as_refusal(), database_refusals(), audited(by):
        with connection.cursor() as cursor:
            cursor.execute(LOCK_WAIT)
            # One post at a time a person, on any medium, so the count below
            # is exact. Taken before the code's row, so waiting holds nothing.
            cursor.execute(PERSON_LOCK, [by.pk])
        medium = locked(ListName.MEDIA_CODES, media_code)
        check_not_flooding(by)
        comment = MediaComment.objects.create(
            media_code_id=medium.code, body=text, created_by=by
        )
    return comment.id


@contextmanager
def busy_as_refusal() -> Iterator[None]:
    """The lock wait running out is `comment_busy`; any other error goes on."""
    try:
        yield
    except OperationalError as error:
        if busy_limit(error) != "lock_timeout":
            raise
        raise refuse("comment_busy") from error


def check_not_flooding(by: User) -> None:
    """At most `COMMENTS_PER_MINUTE` a person: comments can't be deleted."""
    recent = MediaComment.objects.filter(
        created_by=by, created_at__gt=TransactionNow() - timedelta(minutes=1)
    )
    if recent.count() >= COMMENTS_PER_MINUTE:
        raise refuse("comment_too_fast")


def comments_of(media_code: str, *, page: int | str = 1) -> Page[CommentShown]:
    """The code's comments, newest first, `COMMENTS_PAGE` a page (AC12). A bad
    or out-of-range page is the first or last page, never an error."""
    with suppress(ValueError):  # not a number: `get_page` gives the first page
        if int(page) < 1:
            page = 1  # 0 and below are the first page, not the last (AC12)
    newest_first = (
        MediaComment.objects.filter(media_code_id=media_code)
        .select_related("created_by", "version")
        .order_by("-id")
    )
    paginator = Paginator(newest_first, COMMENTS_PAGE)
    found = paginator.get_page(page)
    # The same count and page numbers, over the shown comments.
    pages = cast("Paginator[CommentShown]", paginator)
    return Page([shown(each) for each in found], found.number, pages)


def shown(comment: MediaComment) -> CommentShown:
    return CommentShown(
        id=comment.id,
        body=comment.body,
        posted_at=comment.created_at,
        posted_by=staff_name(comment),
        version_no=comment.version.version_no if comment.version else None,
    )
