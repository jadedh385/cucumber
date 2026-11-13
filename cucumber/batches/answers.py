"""How the batch pages show a refusal: the core's answer, naming the entry (F1)."""

from django import forms

from cucumber.batches.pages import explained
from cucumber.core.answers import refused_on as refused_on_form
from cucumber.core.refusals import Refused


def refused_on(form: forms.Form, refusal: Refused) -> bool:
    """Under its field, or on top; a below-zero or blocked Void says which entry."""
    return refused_on_form(form, explained(refusal))
