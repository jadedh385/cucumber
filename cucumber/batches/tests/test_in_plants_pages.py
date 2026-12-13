"""U5.8a G2: the pages that show the plants figure (design §5, §10).

The service tests are in `test_in_plants.py`.
"""

import re
import uuid

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.test import Client

from cucumber.accounts.tests.helpers import Response, text
from cucumber.batches.tests.available_stock import plants_at
from cucumber.batches.tests.conftest import started
from cucumber.batches.tests.growth_measured import jars, subcultured
from cucumber.batches.tests.measured import contaminate
from cucumber.batches.tests.test_batch_pages import client_of, words
from cucumber.batches.tests.test_dashboard_pages import rows, section, words_of
from cucumber.core.dates import bangkok_today
from cucumber.plants.tests.conftest import plant_in

pytestmark = pytest.mark.django_db

METRICS = "/metrics/"
NOW = "/metrics/now/"
SHEET = "/batches/count/"
RESULTS = "/media/M001/results/"


@pytest.fixture
def plant(user: int) -> int:
    return plant_in("portfolio", user, sku="PHL004")


@pytest.fixture
def boss(supervisor: User) -> Client:
    return client_of(supervisor)


def facts(response: Response) -> list[tuple[str, str]]:
    """The batch page's facts, (label, value) in order."""
    found = re.findall(r"<dt[^>]*>(.*?)</dt>\s*<dd>(.*?)</dd>", text(response), re.S)
    return [(words_of(label), words_of(value)) for label, value in found]


def labels(response: Response) -> list[str]:
    return [label for label, _ in facts(response)]


# ------------------------------------ AC7, F10: one batch's own page and sheet


def test_f10_the_batch_page_has_a_plants_fact_after_counts(
    boss: Client, tech: User, plant: int
) -> None:
    batch = started(tech, plant)  # 12 vessels at P2, 5 a vessel

    found = facts(boss.get(f"/batches/{batch}/"))

    at = labels_of(found).index("Counts")
    assert found[at] == ("Counts", "12 vessels")  # AC7: staff still see vessels
    assert found[at + 1] == ("Plants", "about 60 plants")


def labels_of(found: list[tuple[str, str]]) -> list[str]:
    return [label for label, _ in found]


def test_f10_with_no_number_the_plants_fact_is_one_a_vessel(
    boss: Client, tech: User, plant: int
) -> None:
    batch = started(tech, plant, plants_per_vessel=None)

    assert ("Plants", "12 plants") in facts(boss.get(f"/batches/{batch}/"))


@pytest.mark.parametrize(
    "kind",
    [
        {
            "count_unit": "plant",
            "container_type_code": "jar",
            "plants_per_vessel": None,
        },
        {"stage_code": "S0", "media_code": None},
        {
            "stage_code": "S0",
            "media_code": None,
            "count_unit": "mg",
            "plants_per_vessel": None,
            "qty": 400,
        },  # fmt: skip
        {
            "stage_code": "S0",
            "media_code": None,
            "count_unit": "seed",
            "plants_per_vessel": None,
            "qty": 50,
        },  # fmt: skip
    ],
    ids=["plant", "S0 vessels", "mg", "seed"],
)
def test_f10_no_plants_fact_when_the_count_is_already_the_figure(
    boss: Client, tech: User, plant: int, kind: dict[str, object]
) -> None:
    batch = started(tech, plant, **kind)

    assert "Plants" not in labels(boss.get(f"/batches/{batch}/"))


def test_ac7_the_count_sheet_row_shows_the_plants_beside_the_vessels(
    tech: User, user: int
) -> None:
    collection = plant_in("collection", user, sku="PHL007")
    started(tech, collection, qty=24)  # 5 a vessel

    shown = words(client_of(tech).get(SHEET))

    assert "P2 · 24 vessels (about 120 plants) · Never counted" in shown


def test_ac7_count_entry_still_counts_vessels(tech: User, user: int) -> None:
    collection = plant_in("collection", user, sku="PHL007")
    batch = started(tech, collection, qty=24)
    form = {
        "operation_id": str(uuid.uuid4()),
        "step": "check",
        "date": bangkok_today().isoformat(),
        f"count-{batch}": "20",
    }

    shown = words(client_of(tech).post(SHEET, form))

    assert "24 → 20 vessels" in shown
    assert "plants" not in shown.split("24 → 20 vessels")[1].split("·")[0]


# ------------------------------------------------ F8: chart 1 and its list


def test_f8_chart_1_says_about_and_its_list_adds_up_to_the_bar(
    boss: Client, tech: User, plant: int
) -> None:
    started(tech, plant)  # about 60
    started(tech, plant, plants_per_vessel=None, qty=8)  # 8
    plants_at(tech, plant, 10, stage="P2")  # 10

    chart = words_of(section(boss.get(METRICS), "chart-now"))
    listed = words(boss.get(NOW, {"stage": "P2", "unit": "plant", "quarantined": "0"}))

    assert "about 78 plants" in chart
    assert "about 60 plants" in listed
    assert "8 plants" in listed and "about 8 plants" not in listed
    assert "10 plants" in listed and "about 10 plants" not in listed


def test_f8_a_bar_with_no_numbered_vessels_has_no_about(
    boss: Client, tech: User, plant: int
) -> None:
    started(tech, plant, plants_per_vessel=None)

    chart = words_of(section(boss.get(METRICS), "chart-now"))

    assert "12 plants" in chart
    assert "about" not in chart


def test_f8_s0_vessels_stay_in_vessels(boss: Client, tech: User, plant: int) -> None:
    started(tech, plant, stage_code="S0", media_code=None, qty=6)

    chart = section(boss.get(METRICS), "chart-now")

    assert "In vessels" in words_of(chart) or "6 vessels" in words_of(chart)
    assert len(rows(chart)) == 1


# ---------------------------------------- AC6: Metrics, medium, multiplication


def five_numbered(tech: User, plant: int) -> list[int]:
    """Five batches of 20 vessels, 5 a vessel: about 500 plants put on."""
    return [started(tech, plant, qty=20) for _ in range(5)]


def test_ac6_a_metrics_line_says_of_about(boss: Client, tech: User, plant: int) -> None:
    contaminate(tech, five_numbered(tech, plant)[0], 5)

    shown = words(boss.get(METRICS, {"by": "plant"}))

    assert "5.0 % (25 of about 500)" in shown


def test_ac6_the_dashboard_says_of_about(boss: Client, tech: User, plant: int) -> None:
    contaminate(tech, five_numbered(tech, plant)[0], 5)

    page = boss.get(METRICS)

    assert "(25 of about 500)" in words_of(section(page, "chart-weeks"))
    assert "(25 of about 500)" in words_of(section(page, "chart-media"))


def test_ac6_the_medium_results_list_marks_exactly_the_numbered_batches(
    boss: Client, tech: User, plant: int
) -> None:
    numbered = started(tech, plant)
    started(tech, plant, plants_per_vessel=None, qty=7)

    page = boss.get(f"{RESULTS}batches/", {"v": "none", "unit": "plant"})
    shown = words(page)

    assert page.status_code == 200
    assert shown.count("about 60") == 1  # the numbered batch's row
    assert "Total about 67" in shown
    assert f"/batches/{numbered}/" in text(page)


def test_ac6_a_factor_from_a_numbered_parent_says_about(
    boss: Client, tech: User, plant: int
) -> None:
    parent = jars(tech, plant, plants_per_vessel=5)
    for _ in range(5):
        subcultured(tech, parent, used=2, children=2, per_child=3)

    shown = words(boss.get(METRICS, {"by": "factor"}))

    assert "about 3.0" in shown


# ------------------------------------------------------ F9: the plant page


def test_f9_the_plant_page_rows_add_up_to_the_total(tech: User, user: int) -> None:
    plant = plant_in("portfolio", user, sku="PHL004")
    started(tech, plant, stage_code="P4", media_code=None, qty=12)  # about 60
    plants_at(tech, plant, 25)

    section_html = re.search(
        r'<section id="availability".*?</section>',
        text(client_of(tech).get(f"/plants/{plant}/")),
        re.S,
    )
    assert section_html
    shown = words_of(section_html[0])

    assert "Available to sell: Yes, about 85 plants" in shown
    assert "about 60 plants" in shown
    assert "25 plants" in shown


def test_f9_the_plants_list_says_about(tech: User, user: int) -> None:
    plant = plant_in("portfolio", user, sku="PHL004")
    started(tech, plant, stage_code="P4", media_code=None, qty=12)

    assert "Yes · about 60 plants" in words(client_of(tech).get("/plants/"))


# ----------------------------------------------------- help texts (§4.2)


@pytest.mark.parametrize("by", ["plant", "factor"])
def test_the_help_text_says_vessels_count_as_plants(boss: Client, by: str) -> None:
    shown = words(boss.get(METRICS, {"by": by}))

    assert "Vessels count as plants, except at the Seeds stage" in shown


# ------------------------------------------------- AC8: nothing is written


def checksums() -> tuple[object, ...]:
    with connection.cursor() as cursor:
        found = []
        for table in ("batches", "events", "audit_log"):
            cursor.execute(
                f"SELECT count(*), md5(coalesce(string_agg(t::text, ',' ORDER BY id),"  # noqa: S608
                f" '')) FROM {table} t"
            )
            found.append(cursor.fetchone())
        return tuple(found)


def test_ac8_reading_every_page_writes_nothing(
    boss: Client, tech: User, plant: int
) -> None:
    batch = started(tech, plant, stage_code="P4")
    parent = jars(tech, plant)
    subcultured(tech, parent, used=2, children=2, per_child=3)
    before = checksums()

    for address in (
        METRICS,
        f"{METRICS}?by=plant",
        f"{METRICS}?by=factor",
        f"{NOW}?stage=P4&unit=plant&quarantined=0",
        RESULTS,
        f"{RESULTS}batches/?v=none&unit=plant",
        f"/batches/{batch}/",
        f"/plants/{plant}/",
        "/plants/",
    ):
        assert boss.get(address).status_code == 200, address

    assert checksums() == before
