"""How a form page answers a refusal (U1.1 design §5): plant and batch pages."""

from typing import Any

from django import forms
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render

from cucumber.core.refusals import Refused
from cucumber.core.requests import is_htmx


def answer_refused(
    request: HttpRequest, page: str, fragment: str, context: dict[str, Any]
) -> HttpResponse:
    """htmx: the form alone, 422; a plain POST: the whole page, 200."""
    if is_htmx(request):
        return render(request, fragment, context, status=422)
    return render(request, page, context)


def refused_on(form: forms.Form, refusal: Refused) -> bool:
    """Under its field (escaped), or on top of the form; True when under a field."""
    field = getattr(refusal, "field", None) or getattr(form, "REFUSAL_FIELDS", {}).get(
        refusal.rule
    )
    under_field = field in form.fields
    form.add_error(field if under_field else None, refusal.message)
    return under_field
