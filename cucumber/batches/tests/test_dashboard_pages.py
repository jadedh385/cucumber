"""U5.3 AC1, AC4, AC5, AC7–AC12, design F12–F17, §5, §6: the Dashboard page,
the lists behind its bars, and the filters.

Page contracts in design §15: `/metrics/` (`?from=&to=&plant=&me=`) is the
Dashboard; each chart is a `<section id="chart-…">` of tables, no bars.
"""

import html
import re
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import pytest
from django.contrib.auth.models import User
from django.test import Client

from cucumber.accounts.tests.helpers import Response, text
from cucumber.batches.tests.available_stock import plants_at, quarantined

# U5.8a: vessels count as plants in reports; with no number, one plant each.
from cucumber.batches.tests.conftest import started_unnumbered as started
from cucumber.batches.tests.growth_measured import jars, moved, started_on, subcultured
from cucumber.batches.tests.measured import contaminate, five_batches, five_used_55_made
from cucumber.batches.tests.test_batch_pages import client_of, field_names, links, words
from cucumber.batches.tests.test_metric_pages import (
    BAD_DATE,
    BATCHES,
    METRICS,
    NO_BATCHES,
    NO_OUTPUT,
    field_value,
)
from cucumber.core.dates import bangkok_today, iso_week
from cucumber.plants.tests.conftest import plant_in

pytestmark = pytest.mark.django_db

NOW = "/metrics/now/"
CHARTS = {  # AC1's order
    "chart-now": "Units in each stage now",
    "chart-weeks": "Contamination % by week",
    "chart-output": "Units made by week",
    "chart-media": "Contamination % by medium",
    "chart-factors": "Multiplication factor by plant",
    "chart-stages": "Median days in each stage",
}
NO_PLANT = "Choose a plant from the list."
TEMPLATES = Path(__file__).parents[1] / "templates" / "batches"
WORKERS = ["admin", "supervisor", "tech"]
EVERY_ROLE = [*WORKERS, "read_only"]


@pytest.fixture
def plant(user: int) -> int:
    return plant_in("portfolio", user, sku="PHL004")


@pytest.fixture
def other_plant(user: int) -> int:
    return plant_in("portfolio", user, sku="PHL005", full_name="Birkin")


@pytest.fixture
def boss(supervisor: User) -> Client:
    return client_of(supervisor)


def section(response: Response, chart: str) -> str:
    """One chart's HTML."""
    found = re.search(
        rf'<section[^>]*\bid="{chart}"[^>]*>(.*?)</section>', text(response), re.S
    )
    assert found is not None, f"no {chart} section"
    return found[1]


def words_of(markup: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", markup)).split())


def rows(markup: str) -> list[str]:
    return re.findall(r'<tr class="chart-row">.*?</tr>', markup, re.S)


def hrefs(markup: str, path: str) -> list[dict[str, str]]:
    """The query of each link to `path`, blanks kept."""
    found = (
        urlsplit(html.unescape(each)) for each in re.findall(r'href="([^"]*)"', markup)
    )
    return [
        dict(parse_qsl(each.query, keep_blank_values=True))
        for each in found
        if each.path == path
    ]


def address(path: str, query: dict[str, str]) -> str:
    return f"{path}?{'&'.join(f'{name}={value}' for name, value in query.items())}"


def a_week_of_everything(tech: User, plant: int) -> list[int]:
    """Something behind every chart; the five batches put on."""
    batches = five_batches(tech, plant)
    contaminate(tech, batches[0], 3)
    five_used_55_made(tech, batches[1])
    parent = jars(tech, plant)
    for _ in range(5):
        subcultured(tech, parent, used=2, children=2, per_child=3)
    for each in batches[2:]:
        moved(tech, each, "P4")
    return batches


# ------------------------------------------------- F14: where it lives


@pytest.mark.parametrize("query", [{}, {"by": "dashboard"}])
def test_q3_metrics_opens_on_the_dashboard(boss: Client, query: dict[str, str]) -> None:
    page = boss.get(METRICS, query)

    assert page.status_code == 200
    assert "chart-now" in text(page)


def test_q3_the_dashboard_tab_is_first_and_current(boss: Client) -> None:
    tabs = re.findall(
        r'<a class="btn[^"]*" href="(/metrics/[^"]*)"([^>]*)>([^<]*)</a>',
        text(boss.get(METRICS)),
    )

    assert tabs[0][2] == "Dashboard"
    assert [href for href, rest, _ in tabs if 'aria-current="page"' in rest] == [
        METRICS
    ]


def test_q3_the_tables_are_one_tab_away(boss: Client) -> None:
    found = {query.get("by") for query in hrefs(text(boss.get(METRICS)), METRICS)}

    assert {"plant", "medium", "week", "output", "factor", "stage", "saleable"} <= found


def test_q3_a_table_links_back_to_the_dashboard(boss: Client) -> None:
    page = boss.get(METRICS, {"by": "plant"})

    assert {} in hrefs(text(page), METRICS)  # the Dashboard tab: no `by`


# ----------------------------------------------------- AC1: six charts


@pytest.mark.parametrize("fixture", EVERY_ROLE)
def test_ac1_six_charts_in_order_for_every_role(
    request: pytest.FixtureRequest, fixture: str
) -> None:
    page = text(client_of(request.getfixturevalue(fixture)).get(METRICS))

    found = re.findall(
        r'<section[^>]*\bid="(chart-[a-z]+)"[^>]*>\s*<h2[^>]*>([^<]*)</h2>', page
    )

    assert [(chart, heading.strip()) for chart, heading in found] == list(
        CHARTS.items()
    )


# ------------------------------------------------------- AC2: chart 1


def test_ac2_units_in_each_stage_with_quarantined_apart(
    boss: Client, tech: User, plant: int
) -> None:
    twenty = plants_at(tech, plant, 20, stage="P2")
    quarantined(tech, twenty, 4)
    plants_at(tech, plant, 7, stage=None)

    chart = words_of(section(boss.get(METRICS), "chart-now"))

    assert re.search(
        r"Stage Units .*P2.* 16 plants .*No stage.* 7 plants"
        r" .*Quarantined .*P2.* 4 plants",
        chart,
    )


def test_ac2_a_bar_opens_its_open_batches(boss: Client, tech: User, plant: int) -> None:
    one, two = started(tech, plant), started(tech, plant)
    held = quarantined(tech, one, 2)

    chart = section(boss.get(METRICS), "chart-now")
    queries = hrefs(chart, NOW)

    assert {"stage": "P2", "unit": "plant", "quarantined": "0", "plant": ""} in queries
    main = boss.get(address(NOW, {"stage": "P2", "unit": "plant", "quarantined": "0"}))
    apart = boss.get(address(NOW, {"stage": "P2", "unit": "plant", "quarantined": "1"}))
    assert {f"/batches/{one}/", f"/batches/{two}/"} <= links(main)
    assert f"/batches/{held}/" not in links(main)
    assert f"/batches/{held}/" in links(apart)


@pytest.mark.parametrize(
    "query",
    [
        {"stage": "P9", "unit": "vessel", "quarantined": "0"},
        {"stage": "P2", "unit": "jar", "quarantined": "0"},
        {"stage": "P1", "unit": "vessel", "quarantined": "0"},  # nothing there
        {"stage": "P2", "unit": "vessel", "quarantined": "0", "plant": "abc"},
        {"stage": "P2", "unit": "vessel", "quarantined": "0", "plant": "99999"},
        {"stage": "P2", "unit": "vessel", "quarantined": "maybe"},
    ],
)
def test_f9_a_bad_list_address_is_the_404_page(
    boss: Client, tech: User, plant: int, query: dict[str, str]
) -> None:
    started(tech, plant)

    assert boss.get(address(NOW, query)).status_code == 404


@pytest.mark.parametrize(
    "query", ["quarantined=0&unit=plant&stage=%00", "quarantined=0&unit=%00&stage="]
)
def test_g4_a_nul_byte_is_the_404_page(boss: Client, query: str) -> None:
    assert boss.get(f"{NOW}?{query}").status_code == 404


# ------------------------------------------------ AC4: never one scale


def test_ac4_each_count_unit_is_its_own_row(
    boss: Client, tech: User, plant: int
) -> None:
    """U5.8a: P2 vessels join the plants; S0 vessels stay a row of their own."""
    started(tech, plant)  # 12 vessels at P2
    started(tech, plant, stage_code="S0", qty=6)
    plants_at(tech, plant, 30, stage="P2")

    found = [words_of(each) for each in rows(section(boss.get(METRICS), "chart-now"))]

    assert len(found) == 2  # never added together
    assert any(row.endswith("42 plants") for row in found)
    assert any(row.endswith("6 vessels") for row in found)


# ------------------------------------ AC5, F11, F12: bars and their words


def test_ac5_a_rate_below_5_batches_has_words(
    boss: Client, tech: User, plant: int
) -> None:
    for _ in range(4):
        started(tech, plant)

    page = boss.get(METRICS)

    for chart in ("chart-weeks", "chart-media"):
        assert "Not enough batches yet" in words_of(section(page, chart))
    assert len(rows(section(page, "chart-now"))) == 1  # counts always (Q1)


def test_q1_units_made_are_drawn_from_one_batch(
    boss: Client, tech: User, plant: int
) -> None:
    five_used_55_made(tech, started(tech, plant))

    chart = section(boss.get(METRICS), "chart-output")

    assert len(rows(chart)) == 1
    assert "55 made" in words_of(chart)


def test_g5_every_chart_is_a_table_with_headings(
    boss: Client, tech: User, plant: int
) -> None:
    a_week_of_everything(tech, plant)

    page = boss.get(METRICS)

    headings = {
        "chart-now": ["Stage", "Units"],
        "chart-weeks": ["Week", "Contamination"],
        "chart-output": ["Week", "Made"],
        "chart-media": ["Medium", "Contamination"],
        "chart-factors": ["Plant", "Factor"],
        "chart-stages": ["Stage", "Days"],
    }
    for chart, expected in headings.items():
        found = re.findall(r'<th scope="col"[^>]*>(.*?)</th>', section(page, chart))
        assert found[:2] == expected, chart


def test_g5_the_charts_are_rows_with_no_bars(
    boss: Client, tech: User, plant: int
) -> None:
    a_week_of_everything(tech, plant)

    page = text(boss.get(METRICS))

    assert rows(page)
    assert "<progress" not in page


def test_ac8_the_value_is_written_on_each_row(
    boss: Client, tech: User, plant: int
) -> None:
    batches = five_batches(tech, plant)
    contaminate(tech, batches[0], 3)

    page = boss.get(METRICS)

    assert "3.0 % (3 of 100)" in words_of(section(page, "chart-weeks"))
    assert "3.0 % (3 of 100)" in words_of(section(page, "chart-media"))
    assert "97 plants" in words_of(section(page, "chart-now"))


def test_q3_chart_5_lists_only_plants_with_a_factor(
    boss: Client, tech: User, plant: int, other_plant: int
) -> None:
    parent = jars(tech, plant)
    for _ in range(5):
        subcultured(tech, parent, used=2, children=2, per_child=3)
    subcultured(tech, jars(tech, other_plant), used=2, children=2, per_child=3)

    chart = words_of(section(boss.get(METRICS), "chart-factors"))

    assert "PHL004" in chart
    assert "PHL005" not in chart
    assert "1 more plant: not enough sessions yet" in chart


def test_u5_8a_chart_5_puts_vessel_and_plant_sessions_in_one_line(
    boss: Client, tech: User, plant: int
) -> None:
    parent = jars(tech, plant)
    for _ in range(5):
        subcultured(tech, parent, used=2, children=2, per_child=3)
    in_plants = jars(tech, plant, count_unit="plant", plants_per_vessel=None)
    subcultured(tech, in_plants, used=2, children=2, per_child=3, count_unit="plant")

    chart = words_of(section(boss.get(METRICS), "chart-factors"))

    assert "In plants" in chart
    assert "In vessels" not in chart


# ---------------------------------------------------- AC6: the filters


def test_ac6_a_plant_narrows_every_chart(
    boss: Client, tech: User, plant: int, other_plant: int
) -> None:
    a_week_of_everything(tech, plant)
    started(tech, other_plant)

    page = boss.get(METRICS, {"plant": other_plant})

    assert page.status_code == 200
    assert len(rows(section(page, "chart-now"))) == 1  # its one batch
    assert "12 plants" in words_of(section(page, "chart-now"))
    assert "Not enough batches yet (1 of 5)" in words_of(section(page, "chart-weeks"))


def test_ac6_dates_leave_chart_1_alone(boss: Client, tech: User, plant: int) -> None:
    a_week_of_everything(tech, plant)

    page = boss.get(METRICS, {"from": "2001-01-01", "to": "2001-01-02"})

    assert len(rows(section(page, "chart-now"))) > 0
    for chart in ("chart-weeks", "chart-output", "chart-media", "chart-factors"):
        assert rows(section(page, chart)) == []


def test_f15_the_plant_picker_lists_plants_with_batches(
    boss: Client, tech: User, plant: int, other_plant: int
) -> None:
    started(tech, plant)

    picker = re.search(
        r'<select[^>]*name="plant"[^>]*>(.*?)</select>', text(boss.get(METRICS)), re.S
    )

    assert picker is not None
    options = re.findall(r"<option[^>]*>\s*([^<]*?)\s*</option>", picker[1])
    assert options[0] == "All plants"
    assert len(options) == 2 and options[1].startswith("PHL004 · ")


@pytest.mark.parametrize("chosen", ["abc", "99999", "other"])
def test_f15_a_plant_not_in_the_list_says_so(
    boss: Client, tech: User, plant: int, other_plant: int, chosen: str
) -> None:
    started(tech, plant)

    page = boss.get(METRICS, {"plant": other_plant if chosen == "other" else chosen})

    assert page.status_code == 200
    assert NO_PLANT in words(page)
    assert rows(text(page)) == []


def test_bad_dates_say_so_and_draw_nothing(
    boss: Client, tech: User, plant: int
) -> None:
    started(tech, plant)

    page = boss.get(METRICS, {"from": "abc"})

    assert BAD_DATE in words(page)
    assert rows(text(page)) == []


def test_q4_chart_6_opens_on_all_dates_and_says_so(
    boss: Client, tech: User, plant: int
) -> None:
    old = started_on(tech, plant, 400)
    moved(tech, old, "P4")

    page = boss.get(METRICS)
    chart = section(page, "chart-stages")

    assert field_value(page, "from") != ""  # the rest open on 12 weeks
    assert "All dates" in words_of(chart)
    assert {"from": "", "to": ""}.items() <= hrefs(chart, METRICS)[0].items()


def test_q4_chart_6_follows_picked_dates(boss: Client, tech: User, plant: int) -> None:
    chosen = {"from": "2026-11-01", "to": "2026-11-30"}

    chart = section(boss.get(METRICS, chosen), "chart-stages")

    assert "All dates" not in words_of(chart)
    assert chosen.items() <= hrefs(chart, METRICS)[0].items()


# --------------------------------------------- AC8, F13: links behind bars


def test_ac8_every_bar_links_to_a_list_that_opens(
    boss: Client, tech: User, plant: int
) -> None:
    a_week_of_everything(tech, plant)
    page = text(boss.get(METRICS))

    found = [*hrefs(page, BATCHES), *hrefs(page, NOW)]

    assert len(found) >= len(rows(page))
    for query in hrefs(page, BATCHES):
        assert query["back"] == "dashboard"
        assert boss.get(address(BATCHES, query)).status_code == 200
    for query in hrefs(page, NOW):
        assert boss.get(address(NOW, query)).status_code == 200


@pytest.mark.parametrize("chart", list(CHARTS)[1:])
def test_ac8_each_chart_links_to_its_table(
    boss: Client, tech: User, plant: int, chart: str
) -> None:
    a_week_of_everything(tech, plant)
    by = {
        "chart-weeks": "week",
        "chart-output": "output",
        "chart-media": "medium",
        "chart-factors": "factor",
        "chart-stages": "stage",
    }[chart]

    markup = section(boss.get(METRICS), chart)

    assert "See the table" in words_of(markup)
    assert by in {query.get("by") for query in hrefs(markup, METRICS)}


def test_ac8_a_plant_s_bar_lists_that_plant_s_batches(
    boss: Client, tech: User, plant: int, other_plant: int
) -> None:
    mine = five_batches(tech, plant)
    theirs = five_batches(tech, other_plant)

    [query] = hrefs(
        section(boss.get(METRICS, {"plant": plant}), "chart-weeks"), BATCHES
    )
    listed = boss.get(address(BATCHES, query))

    assert query["plant"] == str(plant) and "me" not in query
    assert {f"/batches/{each}/" for each in mine} <= links(listed)
    assert not {f"/batches/{each}/" for each in theirs} & links(listed)
    assert "PHL004" in words(listed)


def test_ac8_back_from_a_list_returns_to_the_dashboard(
    boss: Client, tech: User, plant: int
) -> None:
    five_batches(tech, plant)
    chosen = {"plant": str(plant), "from": "2026-01-01", "to": ""}
    [query] = hrefs(section(boss.get(METRICS, chosen), "chart-weeks"), BATCHES)

    back = [
        each
        for each in hrefs(text(boss.get(address(BATCHES, query))), METRICS)
        if each and "by" not in each  # not the menu's plain `/metrics/`
    ]

    assert back == [chosen]


@pytest.mark.parametrize("chart", ["chart-weeks", "chart-factors"])
def test_g4_back_from_a_team_list_keeps_just_me(
    tech: User, plant: int, chart: str
) -> None:
    a_week_of_everything(tech, plant)
    client = client_of(tech)
    markup = section(client.get(METRICS, {"me": "1"}), chart)
    team = next(query for query in hrefs(markup, BATCHES) if "me" not in query)

    listed = client.get(address(BATCHES, team))

    [back] = [
        each
        for each in hrefs(text(listed), METRICS)
        if each and "by" not in each  # not the menu's plain `/metrics/`
    ]
    assert back["me"] == "1"


# ----------------------------------------------- AC7: no one else's name


@pytest.mark.parametrize("fixture", WORKERS)
def test_ac7_no_one_else_s_name(
    request: pytest.FixtureRequest, other_tech: User, plant: int, fixture: str
) -> None:
    who = request.getfixturevalue(fixture)
    a_week_of_everything(other_tech, plant)

    page = client_of(who).get(METRICS, {"me": "1", "staff": str(other_tech.pk)})

    assert other_tech.first_name not in words(page)
    assert other_tech.email not in text(page)
    assert "staff" not in field_names(page)
    assert "by=staff" not in "".join(
        each for each in re.findall(r'href="([^"]*)"', section(page, "chart-weeks"))
    )


# ------------------------------------------------- AC11, AC12: "Just me"


def test_ac11_just_me_is_off_by_default(
    tech: User, other_tech: User, plant: int
) -> None:
    five_batches(tech, plant)
    page = client_of(tech).get(METRICS)

    assert "me" in field_names(page)
    assert not re.search(r'<input[^>]*name="me"[^>]*\bchecked\b', text(page))
    assert "You" not in words_of(section(page, "chart-weeks"))


def test_ac11_just_me_puts_you_beside_the_team(
    tech: User, other_tech: User, plant: int
) -> None:
    contaminate(tech, five_batches(tech, plant)[0], 2)
    five_batches(other_tech, plant)
    five_used_55_made(tech, started(tech, plant))
    client = client_of(tech)

    page = client.get(METRICS, {"me": "1"})

    for chart in ("chart-weeks", "chart-output", "chart-media"):
        markup = section(page, chart)
        team = [query for query in hrefs(markup, BATCHES) if "me" not in query]
        you = [query for query in hrefs(markup, BATCHES) if query.get("me") == "1"]
        assert "Team" in words_of(markup) and "You" in words_of(markup)
        assert team and you
    # 5 x 20 + 12 vessels + 55 plants made: one line (U5.8a)
    assert "(2 of 167)" in words_of(section(page, "chart-weeks"))
    assert "Team" not in words_of(section(page, "chart-now"))


def test_ac11_the_you_list_is_your_batches(
    tech: User, other_tech: User, plant: int
) -> None:
    mine = five_batches(tech, plant)
    theirs = five_batches(other_tech, plant)
    client = client_of(tech)
    markup = section(client.get(METRICS, {"me": "1"}), "chart-weeks")

    [you] = [query for query in hrefs(markup, BATCHES) if query.get("me") == "1"]
    listed = client.get(address(BATCHES, you))

    assert {f"/batches/{each}/" for each in mine} <= links(listed)
    assert not {f"/batches/{each}/" for each in theirs} & links(listed)
    assert "You" in words(listed)


def test_ac11_a_key_with_none_of_yours_says_so(
    tech: User, other_tech: User, plant: int
) -> None:
    started(tech, plant, media_code="M002")
    five_batches(other_tech, plant)

    chart = words_of(section(client_of(tech).get(METRICS, {"me": "1"}), "chart-media"))

    assert "You: none" in chart


def test_ac12_read_only_gets_no_switch(read_only: User) -> None:
    assert "me" not in field_names(client_of(read_only).get(METRICS))


@pytest.mark.parametrize(
    "query",
    [
        {"me": "1"},
        {"me": "1", "from": "abc"},
        {"me": "on", "plant": "abc"},
    ],
)
def test_ac12_read_only_asking_for_just_me_is_refused(
    read_only: User, query: dict[str, str]
) -> None:
    assert client_of(read_only).get(METRICS, query).status_code == 403


def test_ac12_read_only_is_refused_a_you_list(
    read_only: User, tech: User, plant: int
) -> None:
    five_batches(tech, plant)
    query = {
        "by": "week",
        "key": iso_week(bangkok_today()),
        "unit": "vessel",
        "me": "1",
    }

    assert client_of(read_only).get(address(BATCHES, query)).status_code == 403


def test_ac12_no_address_names_whose_figures_are_you(
    tech: User, other_tech: User, plant: int
) -> None:
    five_batches(other_tech, plant)

    page = client_of(tech).get(
        METRICS, {"me": "1", "staff": str(other_tech.pk), "user": str(other_tech.pk)}
    )

    chart = words_of(section(page, "chart-weeks"))
    assert "You: none" in chart


@pytest.mark.parametrize("by", ["factor", "stage", "saleable"])
def test_f6_growth_lists_have_no_just_me(tech: User, plant: int, by: str) -> None:
    a_week_of_everything(tech, plant)
    client = client_of(tech)
    [query, *_] = hrefs(text(client.get(METRICS, {"by": by})), BATCHES)

    assert client.get(address(BATCHES, {**query, "me": "1"})).status_code == 404


@pytest.mark.parametrize("plant_value", ["abc", "99999", "1.5"])
def test_f13_a_bad_plant_on_a_list_is_the_404_page(
    boss: Client, tech: User, plant: int, plant_value: str
) -> None:
    five_batches(tech, plant)
    query = {"by": "week", "key": iso_week(bangkok_today()), "unit": "vessel"}

    assert (
        boss.get(address(BATCHES, {**query, "plant": plant_value})).status_code == 404
    )


# ------------------------------------------------------- AC10: no data


def test_ac10_no_data_each_chart_says_so(boss: Client) -> None:
    page = boss.get(METRICS)

    assert page.status_code == 200
    assert "No open batches." in words_of(section(page, "chart-now"))
    assert NO_BATCHES in words_of(section(page, "chart-weeks"))
    assert NO_OUTPUT in words_of(section(page, "chart-output"))
    assert NO_BATCHES in words_of(section(page, "chart-media"))
    assert "No subcultures between these dates." in words_of(
        section(page, "chart-factors")
    )
    assert "No batches entered a stage between these dates." in words_of(
        section(page, "chart-stages")
    )
    assert rows(text(page)) == []


# ------------------------------------------------------------ every page


@pytest.mark.parametrize("name", ["dashboard.html", "_bars.html", "metrics_now.html"])
def test_f12_no_inline_style_in_the_templates(name: str) -> None:
    assert "style=" not in (TEMPLATES / name).read_text()


def test_the_now_list_is_get_only_and_never_cached(
    boss: Client, tech: User, plant: int
) -> None:
    started(tech, plant)
    where = address(NOW, {"stage": "P2", "unit": "plant", "quarantined": "0"})

    response = boss.get(where)

    assert response.status_code == 200
    assert boss.post(where).status_code == 405
    assert (
        "no-cache" in response["Cache-Control"]
        or "no-store" in response["Cache-Control"]
    )


def test_an_account_with_no_role_is_refused(no_role: User) -> None:
    client = client_of(no_role)

    assert client.get(METRICS).status_code == 403
    assert (
        client.get(
            address(NOW, {"stage": "P2", "unit": "vessel", "quarantined": "0"})
        ).status_code
        == 403
    )
