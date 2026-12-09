"""U5.2 AC7, AC8 (D-34): the rule is written once and nobody types the answer.

AC8 reads plain text, so a field name inside a string (`.values(...)`,
`filter(...)`) is caught too; `references/tests/test_codes_in_one_place.py`
reads string literals only and would miss the names (design §1). Tests and
migrations are left out: tests set the field up, migrations made it.
"""

import importlib
import re
from pathlib import Path

import pytest
from django import forms
from django.apps import apps

ROOT = Path(__file__).resolve().parents[2]  # the `cucumber` package

# Each name, and the only files outside tests and migrations that may say it.
ALLOWED = {
    "min_saleable_qty": {"plants/models.py", "batches/availability.py"},
    "SALEABLE_STAGE": {
        "references/fixed.py",
        "batches/availability.py",
        "batches/growth.py",  # F12: times "weeks to saleable", a duration
    },
    "DEFAULT_MIN_SALEABLE_QTY": {"references/fixed.py", "batches/availability.py"},
}
# A name that would hold the answer itself (AC7).
ANSWER = re.compile(r"avail|sellable|saleable", re.IGNORECASE)


def app_sources() -> dict[str, str]:
    return {
        str(path.relative_to(ROOT)): path.read_text()
        for path in ROOT.rglob("*.py")
        if not {"tests", "migrations"} & set(path.relative_to(ROOT).parts)
    }


@pytest.mark.parametrize("name", list(ALLOWED))
def test_ac8_only_the_availability_service_reads_the_rule_s_names(name: str) -> None:
    pattern = re.compile(rf"\b{name}\b")
    found = {path for path, text in app_sources().items() if pattern.search(text)}

    assert found <= ALLOWED[name], f"{name} read outside the service: {found}"


def test_ac8_the_service_names_every_one_of_them() -> None:
    """The allowlist is not empty by accident: the service is where they live."""
    service = (ROOT / "batches" / "availability.py").read_text()

    assert all(re.search(rf"\b{name}\b", service) for name in ALLOWED)


def test_ac7_no_model_field_holds_availability() -> None:
    """Except `min_saleable_qty`: the hold-back the Owner sets (T-2), not the answer."""
    found = [
        f"{model.__name__}.{field.name}"
        for model in apps.get_models()
        for field in model._meta.get_fields()
        if ANSWER.search(field.name) and field.name != "min_saleable_qty"
    ]

    assert found == []


def form_classes() -> list[type[forms.BaseForm]]:
    """Every form the app defines, from each `*forms.py` module."""
    found: list[type[forms.BaseForm]] = []
    for path in sorted(ROOT.rglob("*forms.py")):
        module = importlib.import_module(
            ".".join(("cucumber", *path.relative_to(ROOT).with_suffix("").parts))
        )
        found += [
            each
            for each in vars(module).values()
            if isinstance(each, type) and issubclass(each, forms.BaseForm)
        ]
    return found


def test_ac7_no_form_has_a_field_for_availability() -> None:
    classes = form_classes()
    found = [
        f"{form.__name__}.{field}"
        for form in classes
        for field in getattr(form, "base_fields", {})
        if ANSWER.search(field)
    ]

    assert classes, "no form found: the scan is reading the wrong place"
    assert found == []
