"""Questions with the Python tool's reading, SQL and answer, for web/test/parity.test.ts.

python scripts/build_parity.py [N]     (default 1500 made-up questions besides those of the four question sets)
"""
import json
import os
import random
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from pyproj import Transformer

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ["SGMP_DATA"] = "island"
from sgmp.dsl import names, to_sql  # noqa: E402
from sgmp.engine import execute  # noqa: E402
from sgmp.parser_rules import PHRASES, read  # noqa: E402
from sgmp.render import summary_line  # noqa: E402

START = ["show", "list", "how many", "total area of", "how much", "what is the land use mix", "top 5", "10 largest", "which",
         "breakdown of", "count", "highest gpr", "please find the", "the 3 biggest", "number of", "", "average", "what share of", "delete"]
WHERE = ["in {}", "within {}", "in {} subzone", "within {d} of {} MRT", "near {} station", "around the MRT at {}", "{d} from {}", "more than {d} from {} MRT",
         "near {}", "within 1,200 m of {} MRT", "{d} away from {} station", "in AMK", "in {} in 2019", "at 238 {} road",
         "in the {} planning area", "in {} and {}", "near {} LRT", "at {}"]
ISLAND = ["in Singapore", "island-wide", "across the whole island", "in the country", ""]
RANK = ["which planning area has the most {l}", "top 5 planning areas for {l} land", "rank subzones in {} by {l} sites", "which subzones in {} have {l}",
        "which three subzones have the most {l} plots", "planning areas ranked by {l} area", "compare towns by number of {l} parcels", "{l} land by subzone in {}",
        "which planning area is the largest", "which planning area has the largest {l}", "which town has no {l} land", "places with more {l} than {}",
        "how many {l} sites are there in each planning area", "how big is the largest {l} in {}", "top 3 land uses in {}", "how many subzones are there in {}",
        "{l} land in {} Road", "which planning area has the 2nd most {l} land", "ratio of {l} to {l} land in {}", "which planning area has the most hectares of {l} sites",
        "top 10 {l} in {} by size", "how much {l} land and how much {l} land in {}"]
END = ["", "", "", "with GPR above {g}", "with plot ratio of at least {g}", "GPR {g} or more", "gpr under {g}", "in ha", "in sqm", "by zoning",
       "more than {d} from an MRT station", "within {d} of the nearest station", "near an MRT station", "not within {d} of any LRT station",
       "more than {d} on foot from an MRT station", "within a 10-minute walk of a station", "over 15 minutes walk from the nearest MRT",
       "within walking distance of a station", "with GPR between {g} and 9", "minimum gpr {g}", "above GPR {g}", "below plot ratio {g}", "GPR {g}+", "gpr {g} parcels", "above {g}", "since 2008",
       "highest gpr", "7 of them", "top 5", "GPR less than or equal to {g}", "GPR at or above {g}", "plot ratio {g}, or above", "GPR{g}", "in sq m",
       "near a school", "w/o roads", "in acres", "by gpr", "\u516c\u56ed", "excluding roads", "larger than 2 ha", "built before 1990"]


def made_up(n, seed=7):
    rng, (pas, szs, sts) = random.Random(seed), names()
    places = [sorted(pas), sorted(szs), sorted(sts)]
    words = [p for p, _ in PHRASES if p not in ("homesland", "railuse", "commercialresidential")] + ["parking", "EC", "Commercial & Residential"]

    def place():
        p = rng.choice(rng.choice(places))
        return rng.choice([p.title(), p.lower(), p.replace("'", "\u2019").title(), p.replace("-", " ")])

    def fill(t):
        while "{}" in t:
            t = t.replace("{}", place(), 1)
        return (t.replace("{l}", rng.choice(words)).replace("{g}", rng.choice(["1.4", "2", "2.8", "3.5", "10"]))
                .replace("{d}", rng.choice(["300 m", "800m", "1 km", "1.2km", "500 metres", "2 kilometres", "20 m", "9 km"])))
    for _ in range(n):
        k = rng.random()
        if k < .25:
            q = f"{rng.choice(RANK)} {rng.choice(END)}"
        elif k < .4:
            q = f"{rng.choice(START)} {{l}} land {rng.choice(ISLAND)} {rng.choice(END)}"
        else:
            q = f"{rng.choice(START)} {{l}} {rng.choice(['parcels', 'land', 'sites', ''])} {rng.choice(WHERE)} {rng.choice(END)}"
        yield " ".join(fill(q).split())


def answer(q):
    p, unread, notes = read(q)
    out = {"q": q, "query": p, "unread": unread, "notes": notes}
    if p["op"] != "refuse":
        r = execute(p)
        t = r.table
        rows = {"list": lambda: [[int(i), round(a, 3)] for i, a in zip(t.OBJECTID, t.AREA_M2)][:60],
                "rank": lambda: [[a, int(b), round(c, 2)] for a, b, c in zip(t.iloc[:, 0], t.parcels, t.area_m2)][:60],
                "breakdown": lambda: [[a, int(b), round(c, 2)] for a, b, c in zip(t.LU_DESC, t.parcels, t.area_m2)]}
        out |= {"sql": to_sql(p), "summary": summary_line(r), "n": int(len(r.parcels)), "m2": round(float(r.parcels.AREA_M2.sum()), 2)}
        if p["op"] in rows:
            out["rows"] = rows[p["op"]]()
    return out


def main(n=1500, out=ROOT / "web" / "public" / "data" / "parity.json"):
    asked = [json.loads(x)["question"] for f in [*sorted((ROOT / "eval").glob("*questions.jsonl")), ROOT / "tests_island" / "wordings.jsonl"] for x in f.read_text(encoding="utf-8").splitlines()]
    with ProcessPoolExecutor(4) as ex:
        rows = list(ex.map(answer, asked + list(made_up(int(n))), chunksize=40))
    Path(out).write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8", newline="\n")
    to_degrees, rng = Transformer.from_crs(3414, 4326, always_xy=True), random.Random(1)
    points = [(rng.uniform(2000, 52000), rng.uniform(20000, 50500)) for _ in range(200)]
    Path(out).with_name("proj.json").write_text(json.dumps([[x, y, *to_degrees.transform(x, y)] for x, y in points]), encoding="utf-8")
    print(len(rows), "questions,", sum(r["query"]["op"] != "refuse" for r in rows), "answered")


if __name__ == "__main__":
    main(*sys.argv[1:])
