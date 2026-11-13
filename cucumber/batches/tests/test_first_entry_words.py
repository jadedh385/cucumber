"""U1.4b F1, design §5.3: the "First: …" line a below-zero refusal gets.

Red until G3: `first_entry_words` is a stub.
"""

import re

import pytest

from cucumber.batches.pages import first_entry_words
from cucumber.core.refusals import refuse

pytestmark = pytest.mark.django_db

NOT_NEGATIVE = "batch_count_not_negative"
MISSING_EVENT = 999_999_999


def test_f1_it_names_the_entry_by_action_and_bangkok_time(fix_out: int) -> None:
    line = first_entry_words(refuse(NOT_NEGATIVE, [fix_out]))

    assert re.fullmatch(r"First: Out of \d{4}-\d\d-\d\d \d\d:\d\d\.", line), line


def test_f1_an_id_that_no_longer_exists_gives_no_line() -> None:
    assert first_entry_words(refuse(NOT_NEGATIVE, [MISSING_EVENT])) == ""


def test_f1_a_refusal_with_no_event_gives_no_line() -> None:
    assert first_entry_words(refuse(NOT_NEGATIVE)) == ""


def test_f1_another_rule_gives_no_line(fix_out: int) -> None:
    assert first_entry_words(refuse("fix_own_entry", [fix_out])) == ""
