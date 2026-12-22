"""The due list (U2.2 design §5). Thin: read the rows, shape the answer.
The rules are in `due.py`; the words in `due_pages.py`.
"""

from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from cucumber.accounts.permissions import Permission, allowed_for
from cucumber.accounts.views import signed_in_user
from cucumber.batches import due, due_pages
from cucumber.core.dates import bangkok_today


@allowed_for(Permission.VIEW_PLANTS)
@never_cache
@require_safe
def subculture_due(request: HttpRequest) -> HttpResponse:
    """`/batches/due/`: Lab batches due or overdue for a subculture."""
    rows = due.due_rows(signed_in_user(request), bangkok_today())
    no_days = not rows and not due.stages_with_days()  # the one extra query (M3)
    context = {
        "head": due_pages.head_text(rows),
        "table": due_pages.table(rows, is_empty_because_no_days=no_days),
    }
    return render(request, "batches/due.html", context)
