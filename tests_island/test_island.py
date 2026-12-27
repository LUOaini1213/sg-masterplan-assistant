"""The whole island: names that mean two things, odd spellings, and answers against a plain second way of counting."""
import json
import sys
import time
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
import pytest
import shapely

from sgmp.cli import ask
from sgmp.engine import execute
from sgmp.parser_rules import norm, parse, unread
from sgmp.scoring import score_item, summarise
from sgmp.vocab import DATA_DIR, LAND_USE_CODES, WHOLE_ISLAND

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "eval"))
import compute_expected  # noqa: E402

R, G = ["RESIDENTIAL"], ["PARK", "OPEN SPACE"]


def near(station, m=400.0):
    return {"station": station, "radius_m": float(m)}


def test_this_is_the_whole_island():
    assert WHOLE_ISLAND and DATA_DIR.name == "island"


@pytest.mark.parametrize("q, want", [
    # 29 planning areas share their name with a station
    ("residential parcels in Novena", {"op": "list", "planning_area": "NOVENA", "land_use": R}),
    ("residential parcels near Novena MRT", {"op": "list", "near": near("NOVENA"), "land_use": R}),
    ("residential parcels within 600 m of Novena", {"op": "list", "near": near("NOVENA", 600), "land_use": R}),
    ("how many hotels are near the MRT at Orchard?", {"op": "count", "near": near("ORCHARD"), "land_use": ["HOTEL"]}),
    ("land use mix around Punggol LRT station", {"op": "breakdown", "near": near("PUNGGOL")}),
    # 65 subzones share it with a station
    ("land use mix in Chinatown", {"op": "breakdown", "subzone": "CHINATOWN"}),
    ("land use mix within 300 metres of Chinatown station", {"op": "breakdown", "near": near("CHINATOWN", 300)}),
    ("parks in Bedok North", {"op": "list", "subzone": "BEDOK NORTH", "land_use": ["PARK"]}),
    ("parks in Bedok", {"op": "list", "planning_area": "BEDOK", "land_use": ["PARK"]}),
    # spelling
    ("commercial land in Peoples Park, in sqm", {"op": "total_area", "subzone": "PEOPLE'S PARK", "land_use": ["COMMERCIAL"]}),
    ("How many commercial plots are in People\u2019s Park?", {"op": "count", "subzone": "PEOPLE'S PARK", "land_use": ["COMMERCIAL"]}),
    ("business park parcels in one-north", {"op": "list", "subzone": "ONE NORTH", "land_use": ["BUSINESS PARK"]}),
    ("business park parcels in One North subzone", {"op": "list", "subzone": "ONE NORTH", "land_use": ["BUSINESS PARK"]}),
    ("count parcels in Lakeside (Business)", {"op": "count", "subzone": "LAKESIDE (BUSINESS)"}),
    ("count parcels in Pasir Panjang 1 with GPR above 2", {"op": "count", "subzone": "PASIR PANJANG 1", "gpr": {"cmp": ">", "value": 2.0}}),
    ("green space in Lorong 8 Toa Payoh in ha", {"op": "total_area", "subzone": "LORONG 8 TOA PAYOH", "land_use": sorted(G)}),
    # two subzones are called PARK and PORT
    ("park parcels in Bedok", {"op": "list", "planning_area": "BEDOK", "land_use": ["PARK"]}),
    ("residential land in Park subzone in ha", {"op": "total_area", "subzone": "PARK", "land_use": R}),
    # numbers
    ("five largest parks in Tampines", {"op": "list", "planning_area": "TAMPINES", "land_use": ["PARK"], "sort": "area_desc", "limit": 5}),
    ("residential parcels in Queenstown, plot ratio 4.2 and above", {"op": "list", "planning_area": "QUEENSTOWN", "land_use": R, "gpr": {"cmp": ">=", "value": 4.2}}),
    ("residential parcels in Bukit Timah with GPR up to 1.4", {"op": "list", "planning_area": "BUKIT TIMAH", "land_use": R, "gpr": {"cmp": "<=", "value": 1.4}}),
])
def test_it_reads(q, want):
    assert parse(q) == want


@pytest.mark.parametrize("q", [
    "residential land within 500 m of Cecil",               # a distance from an area has no centre
    "hotels near Gotham MRT",
    "parks in Bedok and Tampines",
    "parks in Bedok North and Bedok South",
    "residential parcels in Clementi with GPR over 2 and under 3",
    "how many people live in Sengkang?",
    "residential parcels in Johor Bahru",
])
def test_it_refuses(q):
    assert parse(q)["op"] == "refuse"


@pytest.mark.parametrize("q, codes", [
    ("cemetery land in Lim Chu Kang in ha", ["CEMETERY"]),
    ("which plots in Bedok are zoned Residential with Commercial at 1st Storey?", ["RESIDENTIAL WITH COMMERCIAL AT 1ST STOREY"]),
])
def test_a_code_can_be_asked_for_by_its_own_name(q, codes):
    assert parse(q)["land_use"] == codes


def test_every_code_is_read_as_itself():
    assert {c: parse(f"count {c} parcels in Bedok").get("land_use") for c in LAND_USE_CODES} == {c: [c] for c in LAND_USE_CODES}


def test_words_that_were_not_used_are_named():
    assert unread("casino sites in Tampines above GPR 3, please") == ["casino"]
    assert unread("How many commercial plots near Novena MRT have a plot ratio of 3 or more?") == []
    res, _ = ask("how much heliport land is there in Changi?")
    assert "heliport" in res.warnings[0] and not ask("how much park land is there in Changi?")[0].warnings


def test_the_stored_exam_still_scores_the_same():
    """The first run cannot be repeated, but its stored queries can be scored again."""
    parcels, stations = compute_expected.island()
    for name in ("eval_island_rules_first_run", "eval_island_rules"):
        res = json.loads((ROOT / "results" / f"{name}.json").read_text(encoding="utf-8"))
        asked = [json.loads(x) for x in (ROOT / "eval" / "island_questions.jsonl").read_text(encoding="utf-8").splitlines()]
        assert [(o["id"], o["question"]) for o in res["outcomes"]] == [(a["id"], a["question"]) for a in asked]
        for o, a in zip(res["outcomes"], asked):
            key = {} if o["refuse"] else {"op": a["gold"]["op"], "answer": compute_expected.answer(a["gold"], parcels, stations)}
            assert score_item({"refuse": o["refuse"]}, key, o["parsed"])[0] == o["outcome"]
        s = summarise(res["outcomes"])
        assert {k: res[k] for k in s} == s
    assert [o["id"] for o in res["outcomes"] if parse(o["question"]) != o["parsed"]] == []


def test_every_place_is_found_by_its_own_name():
    names = {k: pq.read_table(DATA_DIR / f"{f}.parquet", columns=[c]).column(c).to_pylist() for k, f, c in (
        ("planning_area", "planning_areas", "PLN_AREA_N"), ("subzone", "subzones", "SUBZONE_N"), ("station", "mrt_stations", "STATION"))}
    areas = {norm(a) for a in names["planning_area"]}
    for a in names["planning_area"]:
        assert parse(f"count parcels in {a.title()}") == {"op": "count", "planning_area": a}
    for s in names["subzone"]:
        want = {"op": "count", "subzone": s}
        assert parse(f"count parcels in {s.lower()} subzone") == want
        # "Tiong Bahru Station" alone is the station, and an area comes before a subzone of the same name
        assert norm(s) in areas | {"park", "port"} or s.endswith(" STATION") or parse(f"count parcels in {s.lower()}") == want
    for s in names["station"]:
        assert parse(f"count parcels within 250 m of {s.title()} MRT") == {"op": "count", "near": near(s, 250)}


@pytest.fixture(scope="module")
def plain():
    t = pq.read_table(DATA_DIR / "landuse.parquet").to_pydict()
    return t | {"shape": shapely.from_wkb(t["geometry"])}


def test_a_plain_loop_counts_the_same(plain):
    r = execute({"op": "breakdown", "planning_area": "TAMPINES"})
    want = {}
    for a, u, g in zip(plain["PLN_AREA_N"], plain["LU_DESC"], plain["shape"]):
        if a == "TAMPINES":
            want[u] = want.get(u, 0.0) + g.area
    assert r.value == pytest.approx(want) and len(want) > 10


def test_the_index_finds_what_a_full_scan_finds(plain):
    st = pq.read_table(DATA_DIR / "mrt_stations.parquet").to_pydict()
    circle = shapely.from_wkb(st["geometry"][st["STATION"].index("WOODLANDS")]).buffer(800)
    hit = shapely.intersects(plain["shape"], circle)
    r = execute({"op": "total_area", "near": near("WOODLANDS", 800)})
    assert len(r.parcels) == hit.sum() and r.value == pytest.approx(shapely.area(shapely.intersection(plain["shape"][hit], circle)).sum())


def test_the_data_are_whole():
    m, t = json.loads((DATA_DIR / "MANIFEST.json").read_text(encoding="utf-8")), pq.read_table(DATA_DIR / "landuse.parquet").to_pydict()
    g = shapely.from_wkb(t["geometry"])
    assert len(g) == m["counts"]["landuse"] == len(set(t["OBJECTID"])) and shapely.is_valid(g).all()
    assert sum(a == "" for a in t["PLN_AREA_N"]) == m["parcels_in_no_planning_area"] < 50
    # after the repair and the 1 cm grid the areas are still those URA gives
    mine, ura = shapely.area(g), np.array(t["SHAPE_AREA"])
    assert mine.sum() == pytest.approx(ura.sum(), rel=1e-5) and (abs(mine - ura) / ura)[ura > 500].max() < 0.01


def test_no_query_takes_long():
    execute({"op": "count", "planning_area": "BEDOK"})
    t = time.perf_counter()
    for s in ("BEDOK", "TAMPINES", "JURONG EAST", "WOODLANDS"):
        execute({"op": "total_area", "near": near(s, 1000)})
    assert time.perf_counter() - t < 4


def test_the_list_of_stations_has_names_not_codes():
    st = pq.read_table(DATA_DIR / "mrt_stations.parquet").column("STATION").to_pylist()
    assert {"KEPPEL", "CANTONMENT", "HUME", "SUNGEI BEDOK"} <= set(st) and not [s for s in st if any(c.isdigit() for c in s)]
