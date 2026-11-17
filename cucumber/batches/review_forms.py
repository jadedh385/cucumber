"""The review page's forms (U1.8 §5.2). G2 stub: G3 builds them."""

from django.http import QueryDict


def queue_url(query: QueryDict) -> str:
    """The queue's address from its own valid filters, never the client's (F20)."""
    raise NotImplementedError("U1.8 G3")
