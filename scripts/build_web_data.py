"""Write what the web page needs, from data/island and from the parser's own rules.

python scripts/build_web_data.py [OUT]     (default web/public/data; made at build time, not kept in the repository; --rules for the rules alone)

  rules.json          the word lists and patterns of src/sgmp/parser_rules.py, so that the page reads with the same rules
  index.json          planning areas, subzones, stations, codes
  table.json          one row per parcel: code, GPR, subzone, area, distance to the nearest station
  shapes/<n>.json     the parcels of planning area n: whole centimetres in SVY21, each point as the step from the last
"""
import json
import math
import os
import re
import sys
from pathlib import Path

import pandas as pd
from shapely.geometry import mapping

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ["SGMP_DATA"] = "island"
from sgmp import dsl, parser_rules as rules, vocab  # noqa: E402
from sgmp.data import DATA_DIR, load, station_distance  # noqa: E402


def write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, separators=(",", ":"), ensure_ascii=False), encoding="utf-8", newline="\n")
    return path.stat().st_size


def ring(coords, x0, y0):
    """Closed ring to [x, y, dx, dy, ...] in cm, without the last point, which repeats the first."""
    out, px, py = [], x0, y0
    for x, y in coords[:-1]:
        x, y = round(x * 100), round(y * 100)
        out += [x - px, y - py]
        px, py = x, y
    return out


def shape(g, x0, y0):
    parts = g.geoms if g.geom_type == "MultiPolygon" else [g]
    return [[ring(r.coords, x0, y0) for r in (p.exterior, *p.interiors)] for p in parts]


def outlines(g, name, tolerance):
    """Borders for the overview map, in degrees with five decimals (about a metre)."""
    s = g.assign(geometry=g.geometry.simplify(tolerance)).to_crs(4326)

    def rounded(c):
        return [rounded(x) for x in c] if isinstance(c[0], (list, tuple)) else [round(c[0], 5), round(c[1], 5)]
    return {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"name": n}, "geometry": {"type": x["type"], "coordinates": rounded(x["coordinates"])}}
        for n, x in zip(s[name], (mapping(q) for q in s.geometry))]}


def exams():
    """The first run of every question set, for the page that says how the tool was tested."""
    sets = [("eval_main_rules_first_run", "Two areas, known while the tool was built"), ("eval_heldout_rules_first_run", "Two areas, unseen"),
            ("eval_island_rules_first_run", "Whole island, unseen"), ("eval_island2_rules_first_run", "Rankings, distances and totals, unseen"), ("eval_island3_rules_first_run", "Everyday wording and walks, unseen"),
            ("eval_island4_rules_first_run", "After a rewrite, unseen")]
    keys = ("n_answerable", "n_correct", "n_refusal_items", "n_refused")
    read = {f: json.loads((ROOT / "results" / f"{f}.json").read_text(encoding="utf-8")) for f, _ in sets}
    sql = json.loads((ROOT / "results" / "sql_duckdb.json").read_text(encoding="utf-8"))
    last = next(f for f in ("everyday2_first_run", "everyday_first_run") if (ROOT / "results" / f"{f}.json").exists())
    said = json.loads((ROOT / "results" / f"{last}.json").read_text(encoding="utf-8"))
    return {"everyday": {k: said[k] for k in (*keys, "n_silent_wrong")}, "sets": [{"name": n} | {k: read[f][k] for k in keys} for f, n in sets], "sql": sql}


def finding():
    """How much land for homes is near a station in a straight line and on foot (scripts/build_walk.py)."""
    return json.loads((ROOT / "results" / "walk.json").read_text(encoding="utf-8"))


def rule_book():
    """Everything in parser_rules.py that is data: the page has only the order of the steps."""
    lists = ("UNSAFE OUT_OF_SCOPE HOMES NUM TIDY KINDS UNREADABLE ABOUT_PLACES BESIDE_USE ALSO_USE BOTH_SIDES COMPARED CMP_WORDS ACCESS NEAR_ANY MINUTES "
             "METRES_A_MINUTE AWAY INSIDE CLOSE_TO RAIL DISTANCE THING RANK_KIND RANK ISLAND ASKED_USE GPR GPR_CMPS GPR_IS AFTER_GPR BY_GPR BY_AREA "
             "ONE_LARGEST ORDINAL PLACE_KIND PLACE_ONLY USE PHRASES HARMLESS USED_BY COMMON_WORDS ZONING_WORDS LRT_TOWNS NUMBER_WORDS ONE_PLACE ONE_LIMIT "
             "STATIONS_ONLY ONE_USE NOT_PLACES BUILDINGS USE_ROAD JOIN TWO_CONDITIONS SIDE_BY_SIDE VOCABULARY NOT_SLIPS INTRO PART_OF_A_ZONE TODAY NOT_A_NAME HAS_GPR").split()
    plain = {k: sorted(v) if isinstance(v, set) else v for k, v in ((k, getattr(rules, k)) for k in lists)}
    return plain | {"DEFAULT_RADIUS": dsl.DEFAULT_RADIUS, "RADIUS": [dsl.MIN_RADIUS, dsl.MAX_RADIUS], "ACCESS_RANGE": [dsl.MIN_ACCESS, dsl.MAX_ACCESS],
                    "LAND_USE_CODES": vocab.LAND_USE_CODES}


def main(out=ROOT / "web" / "public" / "data"):
    out = Path(out)
    d = load()
    far = pd.read_parquet(DATA_DIR / "walk.parquet").set_index("OBJECTID")
    lu = d["landuse"].assign(dist=station_distance())
    lu = lu.assign(walk=lu.OBJECTID.map(far.WALK_M))
    areas = [*sorted(d["planning_areas"].PLN_AREA_N), ""]
    region = dict(zip(d["planning_areas"].PLN_AREA_N, d["planning_areas"].REGION_N))
    subzones = [*sorted(d["subzones"].SUBZONE_N), ""]
    sz_no = {s: i for i, s in enumerate(subzones)}
    codes, gprs = vocab.LAND_USE_CODES, sorted(lu.GPR.fillna("").unique())
    code_no, gpr_no = ({v: i for i, v in enumerate(x)} for x in (codes, gprs))
    index, table, total = [], {k: [] for k in ("id", "code", "gpr", "subzone", "half_cm2", "cm", "walk")}, 0
    for n, a in enumerate(areas):
        p = lu[lu.PLN_AREA_N == a].sort_values("OBJECTID")
        x0, y0, x1, y1 = (round(v) for v in p.total_bounds)
        total += write(out / "shapes" / f"{n}.json", {"origin": [x0 * 100, y0 * 100], "parcels": [shape(g, x0 * 100, y0 * 100) for g in p.geometry]})
        index.append({"name": a, "region": region.get(a, ""), "parcels": len(p), "box": [x0 - 1, y0 - 1, x1 + 1, y1 + 1]})
        table["id"] += p.OBJECTID.astype(int).tolist()
        table["code"] += [code_no[c] for c in p.LU_DESC]
        table["gpr"] += [gpr_no[g] for g in p.GPR.fillna("")]
        table["subzone"] += [sz_no[s] for s in p.SUBZONE_N]
        table["half_cm2"] += [round(v * 20000) for v in p.AREA_M2]  # corners on a 1 cm grid: the area is a whole number of these
        table["cm"] += [math.ceil(v * 100) for v in p.dist]  # rounded up: 800.002 m is more than 800 m
        table["walk"] += [round(v * 10) for v in p.walk]  # decimetres, as in walk.parquet; 999990 where there is no route
    st = d["stations"]
    sizes = {
        "rules.json": write(out / "rules.json", rule_book()),
        "index.json": write(out / "index.json", {
            "areas": index, "subzones": subzones, "codes": codes, "gprs": gprs, "vintage": vocab.DATA_VINTAGE,
            "stationFile": "16 December 2026",  # last update of the exits, from their metadata on data.gov.sg (docs/sources.md)
            "subzoneArea": dict(zip(d["subzones"].SUBZONE_N, d["subzones"].PLN_AREA_N)),
            "stations": [[s, round(g.x, 6), round(g.y, 6)] for s, g in zip(st.STATION, st.geometry)]}),
        "table.json": write(out / "table.json", table), "shapes": total,
        "areas.json": write(out / "areas.json", outlines(d["planning_areas"], "PLN_AREA_N", 12)),
        "subzones.json": write(out / "subzones.json", outlines(d["subzones"], "SUBZONE_N", 8)),
        "tests.json": write(out / "tests.json", exams()), "walk.json": write(out / "walk.json", finding())}
    for s in json.dumps(rule_book()), :
        assert not re.search(r"\(\?P<|\(\?i\)|\\A|\\Z", s), "a pattern that JavaScript cannot read"
    print({k: f"{v / 1e6:.1f} MB" for k, v in sizes.items()}, len(lu), "parcels")


if __name__ == "__main__":
    if sys.argv[1:] == ["--rules"]:  # after a change of the parser alone
        write(ROOT / "web" / "public" / "data" / "rules.json", rule_book())
        write(ROOT / "web" / "public" / "data" / "tests.json", exams())
        write(ROOT / "web" / "public" / "data" / "walk.json", finding())
    else:
        main(*sys.argv[1:])
