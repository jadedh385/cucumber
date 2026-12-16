"""The culture line page (U2.1 design §5.1). Thin: `line` finds, `line_pages`
words."""

from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from cucumber.accounts.permissions import Permission, allowed_for
from cucumber.accounts.views import signed_in_user
from cucumber.batches.line import read_line
from cucumber.batches.line_pages import line_url, page_context


@allowed_for(Permission.VIEW_PLANTS)
@never_cache
@require_safe
def line(request: HttpRequest, batch_id: int) -> HttpResponse:
    """`/batches/<id>/line/`: a batch below the top goes to its top's line (F5)."""
    found = read_line(signed_in_user(request), batch_id)
    if found.top_id != batch_id:
        return redirect(line_url(found.top_id))
    return render(
        request, "batches/line.html", page_context(found, request.GET.get("page"))
    )
