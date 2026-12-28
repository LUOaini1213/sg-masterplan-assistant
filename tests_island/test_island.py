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
from sgmp.data import load, station_distance
from sgmp.dsl import to_sql
from sgmp.engine import execute
from sgmp.parser_rules import norm, parse, read, unread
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
    assert unread("private hotel sites in Tampines above GPR 3, please") == ["private"]
    assert "'casino' is not a land use" in parse("casino sites in Tampines above GPR 3, please")["reason"]
    assert unread("How many commercial plots near Novena MRT have a plot ratio of 3 or more?") == []
    res, _ = ask("how much private park land is there in Changi?")
    assert "private" in res.warnings[0] and not ask("how much park land is there in Changi?")[0].warnings


@pytest.fixture(scope="module")
def key_data():
    return compute_expected.island()


@pytest.mark.parametrize("exam", ["island", "island2", "island3", "island4"])
def test_the_stored_exam_still_scores_the_same(exam, key_data):
    """The first run cannot be repeated, but its stored queries can be scored again."""
    asked = [json.loads(x) for x in (ROOT / "eval" / f"{exam}_questions.jsonl").read_text(encoding="utf-8").splitlines()]
    keys = {a["id"]: {} if a["gold"]["op"] == "refuse" else {"op": a["gold"]["op"], "answer": compute_expected.answer(a["gold"], *key_data)} for a in asked}
    for name in (f"eval_{exam}_rules_first_run", f"eval_{exam}_rules"):
        res = json.loads((ROOT / "results" / f"{name}.json").read_text(encoding="utf-8"))
        assert [(o["id"], o["question"]) for o in res["outcomes"]] == [(a["id"], a["question"]) for a in asked]
        for o in res["outcomes"]:
            assert score_item({"refuse": o["refuse"]}, keys[o["id"]], o["parsed"])[0] == o["outcome"]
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


FAR, B2 = {"cmp": "beyond", "distance_m": 800.0}, ["BUSINESS 2"]


@pytest.mark.parametrize("q, want", [
    ("residential land in Punggol more than 800 m from an MRT station, in ha",
     {"op": "total_area", "planning_area": "PUNGGOL", "land_use": R, "access": FAR}),
    ("how many residential parcels in Bukit Timah are over 800 metres from the nearest MRT or LRT station?",
     {"op": "count", "planning_area": "BUKIT TIMAH", "land_use": R, "access": FAR}),
    ("housing in Bedok not within 0.8 km of any station", {"op": "list", "planning_area": "BEDOK", "land_use": R, "access": FAR}),
    ("total park area in Tampines within 400 m of a station",
     {"op": "total_area", "planning_area": "TAMPINES", "land_use": ["PARK"], "access": {"cmp": "within", "distance_m": 400.0}}),
    ("residential parcels within 800 m of Woodlands MRT station", {"op": "list", "near": near("WOODLANDS", 800), "land_use": R}),
    ("which planning area has the most Business 2 land?",
     {"op": "rank", "by": "planning_area", "measure": "area", "island": True, "land_use": B2}),
    ("Top 5 planning areas for park land", {"op": "rank", "by": "planning_area", "measure": "area", "island": True, "land_use": ["PARK"], "limit": 5}),
    ("which planning areas have the most hotels", {"op": "rank", "by": "planning_area", "measure": "count", "island": True, "land_use": ["HOTEL"]}),
    ("Which subzone in Bedok has the most place of worship sites?",
     {"op": "rank", "by": "subzone", "measure": "count", "planning_area": "BEDOK", "land_use": ["PLACE OF WORSHIP"]}),
    ("which planning area has the most residential land more than 800 m from an MRT station?",
     {"op": "rank", "by": "planning_area", "measure": "area", "island": True, "land_use": R, "access": FAR}),
    ("how much cemetery land is there in Singapore?", {"op": "total_area", "island": True, "land_use": ["CEMETERY"]}),
    ("Where is the most industrial land? Top 3 planning areas.",
     {"op": "rank", "by": "planning_area", "measure": "area", "island": True, "land_use": ["BUSINESS 1", "BUSINESS 2"], "limit": 3}),
    ("What is the largest reserve site in Singapore?",
     {"op": "list", "island": True, "land_use": ["RESERVE SITE"], "sort": "area_desc", "limit": 1}),
    ("which planning areas have business park land?",
     {"op": "rank", "by": "planning_area", "measure": "area", "island": True, "land_use": ["BUSINESS PARK"]}),
    ("residential land within walking distance of an MRT station in Bishan",
     {"op": "list", "planning_area": "BISHAN", "land_use": R, "access": {"cmp": "within", "distance_m": 400.0, "by": "walk"}}),
    ("residential land in Tanglin more than 800 m on foot from an MRT station, in ha",
     {"op": "total_area", "planning_area": "TANGLIN", "land_use": R, "access": {"cmp": "beyond", "distance_m": 800.0, "by": "walk"}}),
    ("How many residential parcels in Yishun are within a 10-minute walk of a station?",
     {"op": "count", "planning_area": "YISHUN", "land_use": R, "access": {"cmp": "within", "distance_m": 800.0, "by": "walk"}}),
    ("which planning area has the most residential land more than a 15 minute walk from the nearest MRT station?",
     {"op": "rank", "by": "planning_area", "measure": "area", "island": True, "land_use": R, "access": {"cmp": "beyond", "distance_m": 1200.0, "by": "walk"}}),
    ("20 largest white sites island-wide", {"op": "list", "island": True, "land_use": ["WHITE"], "sort": "area_desc", "limit": 20}),
    ("land use breakdown for the whole of Singapore", {"op": "breakdown", "island": True}),
])
def test_it_reads_questions_about_the_whole_island(q, want):
    assert parse(q) == want


@pytest.mark.parametrize("q", [
    "list all residential parcels in Singapore",                       # thousands of rows: asks for a number
    "which planning area has the least park land?",
    "what percentage of Bedok is residential?",
    "average plot ratio in Queenstown",
    "homes far from an MRT station in Tuas",
    "residential land within a 10-minute walk of Novena MRT",
    "residential land in Bedok more than 90 km from an MRT station",
    "which subzone near Bedok MRT has the most parks?",
    "which subzone in Tampines has the most homes?",
    "how many flats are within 400 m of Punggol MRT?",
    "which planning area has the highest plot ratio?",
    "which planning area has the most green space per person?",
])
def test_it_refuses_what_it_cannot_do(q):
    assert parse(q)["op"] == "refuse"


def test_within_and_beyond_make_the_whole():
    for area in ("PUNGGOL", "TUAS"):
        a, b, all_ = (execute({"op": "total_area", "planning_area": area} | x).value for x in (
            {"access": {"cmp": "within", "distance_m": 600}}, {"access": {"cmp": "beyond", "distance_m": 600}}, {}))
        assert a + b == pytest.approx(all_) and b > 0


def test_a_rank_adds_up_to_the_island():
    r = execute({"op": "rank", "by": "planning_area", "island": True, "land_use": ["PARK"]})
    nowhere = json.loads((DATA_DIR / "MANIFEST.json").read_text(encoding="utf-8"))["parcels_in_no_planning_area"]
    n = execute({"op": "count", "island": True, "land_use": ["PARK"]}).value
    assert 0 <= n - r.table.parcels.sum() <= nowhere and list(r.table.area_m2) == sorted(r.table.area_m2, reverse=True)


def test_the_sql_of_a_walk_is_the_right_way_round():
    for cmp, sign in (("within", "<="), ("beyond", ">")):
        sql = to_sql({"op": "count", "planning_area": "TANGLIN", "access": {"cmp": cmp, "distance_m": 800.0, "by": "walk"}})
        assert f"walk_m {sign} 800 " in sql


def test_the_walk_is_longer_than_the_line_to_the_same_exit():
    far = pq.read_table(DATA_DIR / "walk.parquet").to_pandas()
    assert np.allclose(station_distance().to_numpy(), far.set_index("OBJECTID").LINE_M.reindex(load()["landuse"].OBJECTID).to_numpy(), atol=.06)
    assert len(far) == 113369 and far.notna().all().all() and (far.WALK_M >= far.LINE_M - .5).all()
    here = far[far.WALK_M < 99999]
    assert 1.2 < (here.WALK_M / here.LINE_M)[here.LINE_M > 500].median() < 1.6
    assert 500 < (far.WALK_M == 99999).sum() < 1200  # islands and the like: no route, which is beyond every distance
    assert execute({"op": "count", "subzone": "JURONG ISLAND AND BUKOM", "access": {"cmp": "within", "distance_m": 5000.0, "by": "walk"}}).value == 0


def test_the_finding_is_about_land_and_not_about_parcels():
    w = json.loads((ROOT / "results" / "walk.json").read_text(encoding="utf-8"))
    near = w["within"]["800"]
    assert near["walk_low"] < near["walk"] < near["walk_high"] < near["line"] and all(a["walk_low"] <= a["walk"] <= a["walk_high"] <= a["line"] for a in w["areas"])
    # the circles drawn with shapely give the same share as the points
    lu = [(p, g) for p, g in compute_expected.island()[0] if p["LU_DESC"] in ("RESIDENTIAL", "RESIDENTIAL / INSTITUTION", "RESIDENTIAL WITH COMMERCIAL AT 1ST STOREY", "COMMERCIAL & RESIDENTIAL")]
    assert abs(sum(g.area for _, g in lu) / 1e4 - w["homes_ha"]) < 1
    assert abs(sum(a["ha"] for a in w["areas"]) - w["homes_ha"]) < 5


@pytest.mark.parametrize("question, query", [
    ("land use mix within 1,200 m of Woodlands MRT", {"op": "breakdown", "near": {"station": "WOODLANDS", "radius_m": 1200.0}}),
    ("residential parcels above GPR 3 in Bishan", {"op": "list", "planning_area": "BISHAN", "land_use": R, "gpr": {"cmp": ">", "value": 3.0}}),
    ("GPR 3+ parcels in Bishan", {"op": "list", "planning_area": "BISHAN", "gpr": {"cmp": ">=", "value": 3.0}}),
    ("gpr 3 parcels in Bishan", {"op": "list", "planning_area": "BISHAN", "gpr": {"cmp": "=", "value": 3.0}}),
    ("which planning area is the largest", {"op": "rank", "by": "planning_area", "measure": "area", "island": True}),
    ("residential land by subzone in Bedok", {"op": "rank", "by": "subzone", "measure": "area", "planning_area": "BEDOK", "land_use": R}),
    ("hotels near Orchard", {"op": "list", "land_use": ["HOTEL"], "near": {"station": "ORCHARD", "radius_m": 400.0}}),
    ("parks no more than 500 m from Bishan MRT", {"op": "list", "land_use": ["PARK"], "near": {"station": "BISHAN", "radius_m": 500.0}}),
    ("residential land closer than 500 m to an MRT station in Yishun",
     {"op": "list", "planning_area": "YISHUN", "land_use": R, "access": {"cmp": "within", "distance_m": 500.0}}),
    ("parks no more than 500 m away from the MRT at Bishan", {"op": "list", "land_use": ["PARK"], "near": {"station": "BISHAN", "radius_m": 500.0}}),
    ("residential land in Yishun no more than 500 m from an MRT station",
     {"op": "list", "planning_area": "YISHUN", "land_use": R, "access": {"cmp": "within", "distance_m": 500.0}}),
    ("How many km2 of residential land in AMK", {"op": "total_area", "planning_area": "ANG MO KIO", "land_use": R}),
    ("residential land in Singapore within a five-minute walk of an MRT station, in ha",
     {"op": "total_area", "island": True, "land_use": R, "access": {"cmp": "within", "distance_m": 400.0, "by": "walk"}}),
    ("commercial plots within half a kilometre of Paya Lebar MRT in Geylang",
     {"op": "list", "planning_area": "GEYLANG", "land_use": ["COMMERCIAL"], "near": {"station": "PAYA LEBAR", "radius_m": 500.0}}),
])
def test_wordings_that_a_review_found_misread(question, query):
    assert parse(question) == query


@pytest.mark.parametrize("question, why", [
    ("parks more than 500 m from Bishan MRT", "beyond a distance from one station"), ("parks away from Bishan MRT", "beyond a distance from one station"),
    ("which planning area has no residential land", "negated"), ("which planning area has the largest park", "one large parcel or much land"),
    ("which planning area has the highest residential plot ratio", "not by plot ratio"), ("places with more parks than Bedok", "comparison"),
    ("How much industrial land did Woodlands have in 2019?", "other years"), ("Is 238 Orchard Road residential?", "addresses"),
    ("what does white site mean", "Written Statement"), ("which station has the most residential land within 400 m", "stations cannot be compared"),
    ("residential parcels in Queenstwon", "Did you mean Queenstown?"), ("residential parcels above 3 in Bishan", "comparison"),
    ("land use mix of each planning area", "one place at a time"), ("how far is Punggol from the nearest MRT", "a distance cannot be asked for"),
    ("which area has the most land far from MRT", "please give a distance"),
    ("parcels in Bedok with GPR below 5 and over 3", "one threshold"), ("Which hotels in Orchard are taller than 20 storeys?", "out of scope"),
])
def test_questions_that_are_now_refused_with_their_own_reason(question, why):
    q = parse(question)
    assert q["op"] == "refuse" and why in q["reason"]


def test_numbers_that_were_not_used_are_named():
    q = "the 5 largest residential parcels in Bedok 7, gpr above 2.8"
    assert parse(q)["limit"] == 5 and unread(q) == ["7"]
    q = "land use mix within 1.2 km of Woodlands MRT under Master Plan 2025"
    assert unread(q) == []


def test_the_warnings_of_the_last_question_set():
    """Stored with the parser of the first run: every wrong answer named the words it had not used."""
    w = json.loads((ROOT / "results" / "island3_warnings_first_run.json").read_text(encoding="utf-8"))
    first = json.loads((ROOT / "results" / "eval_island3_rules_first_run.json").read_text(encoding="utf-8"))
    wrong = {o["id"] for o in first["failures"] if o["parsed"]["op"] != "refuse"}
    assert len(wrong) == w["wrong"] == w["wrong_and_warned"] and wrong <= set(w["words"])
    assert w["right_and_warned"] == len(set(w["words"]) - wrong)


@pytest.mark.parametrize("case", [json.loads(x) for x in (Path(__file__).parent / "wordings.jsonl").read_text(encoding="utf-8").splitlines()], ids=lambda c: c["question"])
def test_wordings(case):
    """Checked by hand, most of them after reviewers had found them misread without a warning."""
    q, words, notes = read(case["question"])
    assert (q, words, notes) == (case["query"], case["unread"], case["notes"])
