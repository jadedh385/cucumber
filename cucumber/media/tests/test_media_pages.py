"""U3.4a AC1–AC6a, AC8, F1, F9, design §5: the media pages.

Contracts named at G2 (design §13): the page names `media`, `medium_new`,
`medium`, `medium_version`, `medium_compare`, `medium_edit`; the edit form's
buttons are `button=more_rows|add_component|add_unit|save`, and the form
shows the current rows plus three empty ones.

Red until G3: no `/media/` pages yet (404), the services are stubs.
"""

import re
from collections.abc import Mapping

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext

from cucumber.accounts.tests.helpers import Response, text
from cucumber.batches.tests.test_batch_pages import client_of, words
from cucumber.core.dates import bangkok_today
from cucumber.core.tests.rows import fetch_all
from cucumber.media.services import RECIPE_MAX_LINES
from cucumber.media.tests.support import (
    COMPONENTS,
    G_L,
    MG_L,
    MS_WITH_BA,
    STOCK_COMPONENTS,
    add_stock_items,
    count,
    first_version,
    line,
    lines_of,
    recipe,
    save_next,
    version_numbers,
)
from cucumber.references.lists import ListName
from cucumber.references.tests.support import switched_off

pytestmark = pytest.mark.django_db

CODE = "M003"
MEDIA = "/media/"
MEDIUM = f"/media/{CODE}/"
EDIT = f"/media/{CODE}/edit/"
HTMX = {"HX-Request": "true"}
SPARE_ROWS = 3
NEW_NAME = "Zeatin"  # not one of the stock components
CODE_FORMAT = (
    "A media code is a capital letter and 2 to 9 more capitals or digits, e.g. M001."
)
LABEL_VALID = "Enter a label of up to 100 characters."
OFF_MESSAGE = "That medium is switched off. Ask an Admin to switch it on first."


def new_key() -> str:
    """The key `add_component` made for `NEW_NAME`."""
    return str(
        fetch_all("SELECT code FROM media_components WHERE label = %s", [NEW_NAME])[0][
            0
        ]
    )


@pytest.fixture(autouse=True)
def stock_items(db: None) -> None:
    add_stock_items()


@pytest.fixture
def tech_client(tech: User) -> Client:
    return client_of(tech)


@pytest.fixture
def reader(read_only: User) -> Client:
    return client_of(read_only)


def a_form(based_on: int | str | None = None, **fields: str) -> dict[str, str]:
    """The edit form as the browser posts it: BA and sugar, a reason."""
    posted = {
        "base_medium": "MS",
        "target_ph": "5.8",
        "note": "",
        "row_0_component": "cmp_ba",
        "row_0_amount": "0.5",
        "row_0_unit": MG_L,
        "row_1_component": "cmp_sugar",
        "row_1_amount": "30",
        "row_1_unit": G_L,
        "reason": "First recipe",
        "based_on": "" if based_on is None else str(based_on),
        "button": "save",
    }
    return posted | fields


def post(
    client: Client, data: Mapping[str, str], htmx: bool = False, url: str = EDIT
) -> Response:
    return client.post(url, data, headers=HTMX if htmx else {})


def html(response: Response) -> str:
    return text(response)


def input_value(response: Response, name: str) -> str | None:
    found = re.search(
        rf'<input[^>]*name="{re.escape(name)}"[^>]*value="([^"]*)"', html(response)
    ) or re.search(
        rf'<input[^>]*value="([^"]*)"[^>]*name="{re.escape(name)}"', html(response)
    )
    return found.group(1) if found else None


def selected(response: Response, name: str) -> str | None:
    select = re.search(
        rf'<select[^>]*name="{re.escape(name)}".*?</select>', html(response), re.S
    )
    if select is None:
        return None
    chosen = re.search(r'<option[^>]*value="([^"]*)"[^>]*selected', select.group(0))
    return chosen.group(1) if chosen else ""


def row_count(response: Response) -> int:
    return len(set(re.findall(r'name="row_(\d+)_component"', html(response))))


def submit_buttons(response: Response) -> list[str]:
    """The `button` values of the edit form's submit buttons, in page order,
    whatever order each tag's attributes come in."""
    found = []
    for tag in re.findall(r"<button\b[^>]*>", html(response)):
        value = re.search(r'\bvalue="([a-z_]+)"', tag)
        if 'name="button"' in tag and value:
            found.append(value.group(1))
    return found


def options(response: Response, name: str) -> list[str]:
    """The option values of the dropdown `name`."""
    select = re.search(
        rf'<select[^>]*name="{re.escape(name)}".*?</select>', html(response), re.S
    )
    assert select, f"no dropdown {name}"
    return re.findall(r'<option[^>]*value="([^"]*)"', select.group(0))


def saved_on_today() -> str:
    """The save date as the pages write it, e.g. `25 Nov 2026` (§13)."""
    today = bangkok_today()
    return f"{today.day} {today:%b %Y}"


# --------------------------------------------------------- /media/ (AC1, AC8)


def test_everyone_sees_every_medium_with_its_recipe_state(
    reader: Client, tech: User
) -> None:
    first_version(tech)

    shown = words(reader.get(MEDIA))

    for code in ["G001", "G002", "M001", "M002", "M003", "M004", "R001"]:
        assert code in shown
    assert "No recipe yet" in shown
    assert "Version 1" in shown
    assert saved_on_today() in shown


def test_a_switched_off_medium_says_off(reader: Client) -> None:
    switched_off(ListName.MEDIA_CODES, "M004")

    shown = words(reader.get(MEDIA))

    # M004's own entry, up to the next code, says Off; the others say On.
    assert re.search(r"\bM004\b(?:(?!\b[MGR]00\d\b).)*\bOff\b", shown), shown
    assert re.search(r"\bM003\b(?:(?!\b[MGR]00\d\b).)*\bOn\b", shown), shown


def test_only_a_worker_is_offered_add_a_medium(
    reader: Client, tech_client: Client
) -> None:
    assert "Add a medium" not in words(reader.get(MEDIA))
    assert 'href="/media/new/"' in html(tech_client.get(MEDIA))


# ----------------------------------------------- /media/new/ (D-36, AC9)


def test_ac9_a_tech_adds_a_medium_and_lands_on_its_page(tech_client: Client) -> None:
    response = tech_client.post("/media/new/", {"code": "M005", "label": "MS + AC"})

    assert response.status_code == 302
    assert response["Location"] == "/media/M005/"
    assert "M005" in words(tech_client.get("/media/M005/"))


def test_ac9_a_bad_code_is_refused_by_its_field(tech_client: Client) -> None:
    response = tech_client.post("/media/new/", {"code": "m5", "label": "Lower"})

    assert response.status_code == 200
    assert fetch_all("SELECT 1 FROM media_codes WHERE code = 'm5'") == []
    assert CODE_FORMAT in words(response)


@pytest.mark.parametrize("address", ["/media/new/", EDIT])
def test_ac8_read_only_cannot_open_a_change_page(reader: Client, address: str) -> None:
    assert reader.get(address).status_code == 403
    assert reader.post(address, a_form()).status_code == 403
    assert count("media_recipe_versions") == 0


# -------------------------------------------------- /media/<code>/ (AC1, AC3)


def test_ac1_the_medium_page_shows_the_current_recipe_and_its_versions(
    reader: Client, tech: User
) -> None:
    first_version(tech)
    save_next(tech, recipe(line("cmp_ba", "1"), ph="5.7"), based_on=1, reason="More BA")

    shown = words(reader.get(MEDIUM))

    assert "Current recipe" in shown
    assert "version 2" in shown.lower()
    assert "BA" in shown
    assert "5.7" in shown
    assert "More BA" in shown
    assert "First recipe" in shown
    assert "Change recipe" not in shown


def test_amounts_show_without_trailing_zeros(reader: Client, tech: User) -> None:
    first_version(tech, made=recipe(line("cmp_ba", "0.5000"), line("cmp_naa", "30")))

    shown = words(reader.get(MEDIUM))

    assert "0.5 " in f"{shown} "
    assert "0.5000" not in shown
    assert "30.0000" not in shown


def test_a_worker_is_offered_change_recipe_on_an_on_medium(
    tech_client: Client,
) -> None:
    assert f'href="{EDIT}"' in html(tech_client.get(MEDIUM))

    switched_off(ListName.MEDIA_CODES, CODE)
    assert f'href="{EDIT}"' not in html(tech_client.get(MEDIUM))


def test_a_medium_with_no_recipe_says_so(reader: Client) -> None:
    assert "No recipe yet" in words(reader.get(MEDIUM))


@pytest.mark.parametrize(
    "address",
    ["/media/M999/", f"{MEDIUM}v/1/", f"{MEDIUM}v/0/", "/media/M999/edit/"],
)
def test_an_unknown_medium_or_version_is_the_404_page(
    tech_client: Client, address: str
) -> None:
    assert tech_client.get(address).status_code == 404


def test_ac3_an_old_version_reads_as_it_was(reader: Client, tech: User) -> None:
    first_version(tech)
    save_next(tech, recipe(line("cmp_ba", "1")), based_on=1)

    old = reader.get(f"{MEDIUM}v/1/")

    assert old.status_code == 200
    assert "Sugar" in words(old)
    assert 'name="button"' not in html(old)
    assert f'href="{EDIT}"' not in html(old)
    assert f"{MEDIUM}compare/?a=1&amp;b=2" in html(old)


# --------------------------------------------------------- compare (AC3)


def test_ac3_compare_marks_each_changed_row_in_words(
    reader: Client, tech: User
) -> None:
    first_version(tech)  # BA 0.5 mg/L, sugar 30 g/L
    save_next(
        tech, recipe(line("cmp_ba", "1"), line("cmp_naa", "0.1"), ph="5.7"), based_on=1
    )

    shown = words(reader.get(f"{MEDIUM}compare/", {"a": "1", "b": "2"}))

    assert "Added" in shown  # NAA
    assert "Removed" in shown  # sugar
    assert "Changed" in shown  # BA
    assert "NAA" in shown and "Sugar" in shown and "BA" in shown


@pytest.mark.parametrize(
    "query",
    [{"a": "1", "b": "9"}, {"a": "x", "b": "1"}, {"a": "1"}, {}],
    ids=["unknown", "not a number", "one missing", "none"],
)
def test_compare_with_a_bad_version_is_the_404_page(
    reader: Client, tech: User, query: dict[str, str]
) -> None:
    first_version(tech)

    assert reader.get(f"{MEDIUM}compare/", query).status_code == 404


# -------------------------------------------------- the edit page (F1, F9)


def test_the_edit_page_starts_from_the_current_recipe(
    tech_client: Client, tech: User
) -> None:
    first_version(tech)

    page = tech_client.get(EDIT)

    assert input_value(page, "based_on") == "1"
    assert input_value(page, "base_medium") == "MS"
    assert selected(page, "row_0_component") == "cmp_ba"
    assert input_value(page, "row_0_amount") == "0.5"
    assert selected(page, "row_1_unit") == G_L
    assert row_count(page) == 2 + SPARE_ROWS


def test_a_first_recipe_starts_with_empty_rows_and_no_version(
    tech_client: Client,
) -> None:
    page = tech_client.get(EDIT)

    assert input_value(page, "based_on") == ""
    assert row_count(page) == SPARE_ROWS


def test_f9_enter_in_a_text_box_never_saves(tech_client: Client) -> None:
    """The form's first submit button is the harmless `more_rows`."""
    buttons = submit_buttons(tech_client.get(EDIT))

    assert buttons[0] == "more_rows"
    assert set(buttons) == {"more_rows", "add_component", "add_unit", "save"}


def test_ac2_save_writes_a_version_and_opens_the_medium(tech_client: Client) -> None:
    response = post(tech_client, a_form())

    assert response.status_code == 302
    assert response["Location"] == MEDIUM
    assert version_numbers(CODE) == [1]
    assert [row[1] for row in lines_of(CODE, 1)] == ["cmp_ba", "cmp_sugar"]


def test_ac2_an_htmx_save_redirects_the_whole_page(tech_client: Client) -> None:
    response = post(tech_client, a_form(), htmx=True)

    assert response.status_code == 204
    assert response["HX-Redirect"] == MEDIUM


def test_a_row_left_empty_is_ignored(tech_client: Client) -> None:
    form = a_form(row_0_component="", row_0_amount="", row_0_unit="")

    post(tech_client, form)

    assert [row[1] for row in lines_of(CODE, 1)] == ["cmp_sugar"]


def test_a_row_above_the_cap_is_never_read(tech_client: Client) -> None:
    far = 10 * RECIPE_MAX_LINES
    form = a_form(
        **{
            f"row_{far}_component": "cmp_naa",
            f"row_{far}_amount": "1",
            f"row_{far}_unit": MG_L,
        }
    )

    post(tech_client, form)

    assert [row[1] for row in lines_of(CODE, 1)] == ["cmp_ba", "cmp_sugar"]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"reason": ""}, "Say why you are changing the recipe."),
        ({"row_0_amount": "0"}, "The amount must be a number above 0"),
        ({"target_ph": "15"}, "Target pH must be between 0 and 14"),
    ],
    ids=["reason", "amount", "ph"],
)
def test_a_refusal_shows_by_its_field_and_keeps_what_was_typed(
    tech_client: Client, change: dict[str, str], message: str
) -> None:
    plain = post(tech_client, a_form(**change))
    htmx = post(tech_client, a_form(**change), htmx=True)

    assert plain.status_code == 200
    assert "<html" in html(plain)
    assert htmx.status_code == 422
    assert "<html" not in html(htmx)
    for response in (plain, htmx):
        assert message in words(response)
        assert input_value(response, "base_medium") == "MS"
        assert selected(response, "row_1_component") == "cmp_sugar"
    assert count("media_recipe_versions") == 0


def test_f1_a_save_from_a_stale_page_says_so_and_saves_nothing(
    tech_client: Client, tech: User
) -> None:
    first_version(tech)
    save_next(tech, recipe(line("cmp_ba", "1")), based_on=1)

    response = post(tech_client, a_form(based_on=1, reason="Late"))

    assert "Someone saved a new version while you were editing." in words(response)
    assert f'href="{MEDIUM}v/2/"' in html(response)  # the newest version (F1)
    assert version_numbers(CODE) == [1, 2]


def test_f6_a_save_on_a_switched_off_medium_says_so(tech_client: Client) -> None:
    """The edit page may be open when an Admin switches the medium off."""
    switched_off(ListName.MEDIA_CODES, CODE)

    response = post(tech_client, a_form())

    assert OFF_MESSAGE in words(response)
    assert count("media_recipe_versions") == 0


def test_f9_more_rows_adds_three_and_keeps_everything(tech_client: Client) -> None:
    response = post(tech_client, a_form(button="more_rows", note="Autoclave"))

    assert response.status_code == 200
    assert row_count(response) == 2 + 2 * SPARE_ROWS
    assert input_value(response, "row_0_amount") == "0.5"
    assert "Autoclave" in html(response)
    assert count("media_recipe_versions") == 0


def test_f9_more_rows_never_goes_past_the_cap(tech_client: Client) -> None:
    full = {
        f"row_{index}_{part}": value
        for index in range(RECIPE_MAX_LINES)
        for part, value in (
            ("component", f"cmp_x{index}"),
            ("amount", "1"),
            ("unit", MG_L),
        )
    }

    response = post(tech_client, a_form(button="more_rows", **full))

    assert row_count(response) == RECIPE_MAX_LINES


@pytest.mark.parametrize("htmx", [False, True], ids=["plain", "htmx"])
def test_f9_ac6a_add_component_keeps_the_recipe_being_typed(
    tech_client: Client, htmx: bool
) -> None:
    before = count(COMPONENTS)
    form = a_form(button="add_component", new_component=NEW_NAME, reason="")

    response = post(tech_client, form, htmx=htmx)

    assert response.status_code == 200
    assert count(COMPONENTS) == before + 1
    key = new_key()
    for index in range(2 + SPARE_ROWS):  # in every component dropdown
        assert key in options(response, f"row_{index}_component")
    assert selected(response, "row_0_component") == "cmp_ba"
    assert input_value(response, "row_1_amount") == "30"
    assert input_value(response, "new_component") in {None, ""}
    assert count("media_recipe_versions") == 0


def test_f9_the_new_component_is_offered_but_not_chosen(tech_client: Client) -> None:
    response = post(tech_client, a_form(button="add_component", new_component=NEW_NAME))

    assert selected(response, "row_0_component") == "cmp_ba"
    assert selected(response, "row_1_component") == "cmp_sugar"
    for index in range(2, 2 + SPARE_ROWS):
        assert selected(response, f"row_{index}_component") == ""
    assert new_key() in options(response, "row_2_component")


def test_f9_ac6a_add_unit_adds_a_unit(tech_client: Client) -> None:
    response = post(tech_client, a_form(button="add_unit", new_unit="µmol/L"))

    assert response.status_code == 200
    assert "µmol/L" in html(response)
    assert fetch_all("SELECT 1 FROM media_units WHERE label = 'µmol/L'") == [(1,)]


def test_f9_adding_a_name_already_there_counts_as_done(tech_client: Client) -> None:
    first = post(tech_client, a_form(button="add_component", new_component="BA"))
    again = post(tech_client, a_form(button="add_component", new_component="ba"))

    assert first.status_code == again.status_code == 200
    assert fetch_all(
        "SELECT count(*) FROM media_components WHERE lower(label) = 'ba'"
    ) == [(1,)]


def test_f9_a_bad_new_name_is_refused_by_its_field_and_saves_nothing(
    tech_client: Client,
) -> None:
    response = post(
        tech_client, a_form(button="add_component", new_component="x" * 101)
    )

    assert response.status_code == 200
    assert LABEL_VALID in words(response)
    assert selected(response, "row_0_component") == "cmp_ba"
    assert count(COMPONENTS) == len(STOCK_COMPONENTS)
    assert count("media_recipe_versions") == 0


def test_f9_an_add_runs_no_recipe_rule(tech_client: Client) -> None:
    """An empty reason and a bad amount are not refused by an Add button."""
    form = a_form(
        button="add_unit", new_unit="mL/L", reason="", row_0_amount="not a number"
    )

    response = post(tech_client, form)

    assert "Say why" not in words(response)
    assert "The amount must be" not in words(response)
    assert fetch_all("SELECT 1 FROM media_units WHERE label = 'mL/L'") == [(1,)]


def test_f1_f9_an_add_keeps_the_posted_based_on_not_the_latest(
    tech_client: Client, tech: User
) -> None:
    """Someone saves v2 while this page (from v1) adds a component: the page
    still says v1, so its save is refused instead of undoing v2."""
    first_version(tech)
    save_next(tech, recipe(line("cmp_ba", "1")), based_on=1)

    redrawn = post(
        tech_client, a_form(based_on=1, button="add_component", new_component="IBA")
    )
    assert input_value(redrawn, "based_on") == "1"

    saved = post(tech_client, a_form(based_on=1, reason="From the old page"))
    assert "Someone saved a new version" in words(saved)
    assert f'href="{MEDIUM}v/2/"' in html(saved)
    assert version_numbers(CODE) == [1, 2]


def test_a_read_only_person_cannot_add_a_component_through_the_page(
    reader: Client,
) -> None:
    form = a_form(button="add_component", new_component="Kinetin")

    assert post(reader, form).status_code == 403
    assert count(COMPONENTS) == 4  # the stock items only


# --------------------------------------------------------------- every page


@pytest.mark.parametrize(
    "address", [MEDIA, MEDIUM, f"{MEDIUM}v/1/", f"{MEDIUM}compare/?a=1&b=1", EDIT]
)
def test_every_media_page_is_never_cached(
    tech_client: Client, tech: User, address: str
) -> None:
    first_version(tech)

    cache = tech_client.get(address)["Cache-Control"]

    assert "no-cache" in cache or "no-store" in cache or "max-age=0" in cache


@pytest.mark.parametrize("address", [MEDIA, MEDIUM, EDIT])
def test_no_inline_script_or_style(tech_client: Client, address: str) -> None:
    page = html(tech_client.get(address))

    assert re.search(r"<script(?![^>]*\bsrc=)[^>]*>", page) is None
    assert " style=" not in page


def queries_for(client: Client, address: str) -> int:
    with CaptureQueriesContext(connection) as queries:
        assert client.get(address).status_code == 200
    return len(queries.captured_queries)


def test_the_medium_page_reads_the_same_whatever_the_history(
    reader: Client, tech: User
) -> None:
    """§5.2: a fixed number of queries for 1 version and for 30."""
    first_version(tech)
    once = queries_for(reader, MEDIUM)
    for number in range(2, 31):
        save_next(tech, recipe(line("cmp_ba", str(number))), based_on=number - 1)

    assert queries_for(reader, MEDIUM) == once


def test_the_overview_reads_the_same_whatever_the_recipes(
    reader: Client, tech: User
) -> None:
    once = queries_for(reader, MEDIA)
    for code in ["M001", "M002", "M003", "M004"]:
        first_version(tech, code=code, made=MS_WITH_BA)

    assert queries_for(reader, MEDIA) == once


# ------------------------------------------------------------ G4 review fixes


def test_g4_a_plain_post_saves_a_note_of_two_lines(tech_client: Client) -> None:
    response = post(tech_client, a_form(note="One\r\nTwo"))

    assert response.status_code == 302
    assert fetch_all("SELECT note FROM media_recipe_versions") == [("One\nTwo",)]


def test_g4_a_switched_off_name_is_not_silently_added(tech_client: Client) -> None:
    switched_off(ListName(COMPONENTS), "cmp_kinetin")
    form = a_form(button="add_component", new_component="kinetin")

    response = post(tech_client, form, htmx=True)

    assert response.status_code == 422
    assert "on the list but switched off" in words(response)
    assert input_value(response, "new_component") == "kinetin"


def test_g4_a_row_error_names_the_row_as_numbered_on_the_page(
    tech_client: Client,
) -> None:
    """Row 2 is left blank, so the bad row is the third on the page."""
    form = a_form(
        row_1_component="",
        row_1_amount="",
        row_1_unit="",
        row_2_component="cmp_naa",
        row_2_amount="0",
        row_2_unit=MG_L,
    )

    plain = post(tech_client, form)
    htmx = post(tech_client, form, htmx=True)

    for response in (plain, htmx):
        assert "Row 3: The amount must be a number above 0" in words(response)
        assert "Row 1" in words(response)  # the rows are numbered
    assert htmx.get("HX-Reswap") == "outerHTML show:top"


def test_g4_only_an_error_on_top_scrolls_the_page(tech_client: Client) -> None:
    by_field = post(tech_client, a_form(reason=""), htmx=True)
    more = post(tech_client, a_form(button="more_rows"), htmx=True)

    assert by_field.get("HX-Reswap") is None
    assert more.get("HX-Reswap") is None


def test_g4_a_switched_off_item_kept_on_a_row_says_off_and_saves(
    tech_client: Client, tech: User
) -> None:
    first_version(tech)
    switched_off(ListName(COMPONENTS), "cmp_sugar")

    page = tech_client.get(EDIT)
    response = post(tech_client, a_form(based_on=1, target_ph="5.7"))

    assert "Sugar (off)" in words(page)
    assert selected(page, "row_1_component") == "cmp_sugar"
    assert response.status_code == 302
    assert version_numbers(CODE) == [1, 2]


def test_g4_compare_shows_the_old_and_new_details(reader: Client, tech: User) -> None:
    first_version(tech)  # base MS, pH 5.8, no note
    save_next(
        tech,
        recipe(*MS_WITH_BA.lines, base="Half MS", ph="5.2", note="Autoclave"),
        based_on=1,
    )

    shown = words(reader.get(f"{MEDIUM}compare/", {"a": "1", "b": "2"}))

    assert "Base medium MS Half MS" in shown
    assert "Target pH 5.8 5.2" in shown
    assert "Note — Autoclave" in shown
    assert "Nothing changed" not in shown


@pytest.mark.parametrize("address", [MEDIUM, f"{MEDIUM}v/1/"])
def test_g4_a_target_ph_of_zero_shows(reader: Client, tech: User, address: str) -> None:
    first_version(tech, made=recipe(line("cmp_ba", "1"), ph="0"))

    assert "Target pH 0.0" in words(reader.get(address))


def test_g4_the_edit_page_reads_the_same_whatever_is_switched_off(
    tech_client: Client, tech: User
) -> None:
    first_version(tech)
    once = queries_for(tech_client, EDIT)
    for key in ("cmp_ba", "cmp_sugar"):
        switched_off(ListName(COMPONENTS), key)

    assert queries_for(tech_client, EDIT) == once
