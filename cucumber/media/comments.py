"""Comments on a medium (U3.4b design §4.2, AC11–AC13).

Workers post; everyone who can see media reads them, newest first. A comment
is never changed or deleted: the database refuses it. The version current
when it was posted, and its time, are set by the database (F10).

G2 stubs: built at G3.
"""

from dataclasses import dataclass
from datetime import datetime

from django.contrib.auth.models import User
from django.core.paginator import Page

COMMENT_MAX = 2000
COMMENTS_PER_MINUTE = 10  # per person (security review)
COMMENTS_PAGE = 50  # the full list, a page
COMMENTS_ON_MEDIUM = 20  # the newest, on the medium's own page


@dataclass(frozen=True)
class CommentShown:
    id: int
    body: str
    posted_at: datetime
    posted_by: str  # the staff name; "Former staff #12" once anonymised (AC13)
    version_no: int | None  # None: the code had no recipe yet


def post_comment(by: User, media_code: str, body: str) -> int:
    """Post `body` on `media_code`; the new comment's id (AC11)."""
    raise NotImplementedError("U3.4b G3")


def comments_of(media_code: str, *, page: int | str = 1) -> Page[CommentShown]:
    """The code's comments, newest first, `COMMENTS_PAGE` a page (AC12). A bad
    or out-of-range page is the first or last page, never an error."""
    raise NotImplementedError("U3.4b G3")
