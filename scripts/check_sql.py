"""Run the SQL that the tool shows, in a real spatial database, and compare it with the tool's own answer.

python scripts/check_sql.py duckdb
python scripts/check_sql.py postgis "host=localhost user=postgres password=... dbname=postgres"
"""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ["SGMP_DATA"] = "island"
from sgmp.data import load, walk_distance  # noqa: E402
from sgmp.dsl import to_sql, validate  # noqa: E402
from sgmp.engine import execute  # noqa: E402

TABLES = """
CREATE TABLE mp2025_landuse (objectid integer PRIMARY KEY, lu_desc text NOT NULL, gpr text, gpr_numeric double precision, walk_m double precision,
                             planning_area text NOT NULL, subzone text NOT NULL, geom {geom} NOT NULL);
CREATE TABLE mrt_stations (station text PRIMARY KEY, geom {geom} NOT NULL);
CREATE TABLE station_exits (station text NOT NULL, geom {geom} NOT NULL);
"""
INDEXES = """
CREATE INDEX landuse_geom ON mp2025_landuse USING gist (geom);
CREATE INDEX landuse_area ON mp2025_landuse (planning_area, lu_desc);
CREATE INDEX landuse_subzone ON mp2025_landuse (subzone);
ANALYZE mp2025_landuse;
"""
QUERIES = [
    {"op": "breakdown", "planning_area": "TAMPINES"},
    {"op": "count", "planning_area": "JURONG WEST", "land_use": ["RESIDENTIAL"], "gpr": {"cmp": ">=", "value": 2.8}},
    {"op": "total_area", "subzone": "PEOPLE'S PARK", "land_use": ["COMMERCIAL"]},
    {"op": "total_area", "near": {"station": "WOODLANDS", "radius_m": 800}, "land_use": ["RESIDENTIAL"]},
    {"op": "breakdown", "near": {"station": "PUNGGOL", "radius_m": 400}},
    {"op": "list", "near": {"station": "NOVENA", "radius_m": 500}, "land_use": ["HEALTH & MEDICAL CARE"], "sort": "area_desc"},
    {"op": "list", "planning_area": "QUEENSTOWN", "sort": "gpr_desc", "limit": 15},
    {"op": "list", "planning_area": "BEDOK", "land_use": ["PARK"], "sort": "area_desc", "limit": 5},
    {"op": "rank", "by": "planning_area", "island": True, "land_use": ["BUSINESS 2"], "limit": 5},
    {"op": "rank", "by": "planning_area", "island": True, "land_use": ["RESIDENTIAL"], "access": {"cmp": "beyond", "distance_m": 800}},
    {"op": "rank", "by": "subzone", "planning_area": "BEDOK", "measure": "count", "land_use": ["PLACE OF WORSHIP"]},
    {"op": "rank", "by": "subzone", "island": True, "gpr": {"cmp": ">=", "value": 10}, "limit": 10},
    {"op": "total_area", "planning_area": "PUNGGOL", "land_use": ["RESIDENTIAL"], "access": {"cmp": "within", "distance_m": 400}},
    {"op": "count", "subzone": "SELETAR HILLS", "land_use": ["RESIDENTIAL"], "access": {"cmp": "beyond", "distance_m": 1000}},
    {"op": "breakdown", "planning_area": "TUAS", "access": {"cmp": "beyond", "distance_m": 1500}},
    {"op": "breakdown", "island": True},
    {"op": "total_area", "planning_area": "TANGLIN", "land_use": ["RESIDENTIAL"], "access": {"cmp": "within", "distance_m": 800, "by": "walk"}},
    {"op": "rank", "by": "planning_area", "island": True, "land_use": ["RESIDENTIAL"], "access": {"cmp": "beyond", "distance_m": 800, "by": "walk"}},
    {"op": "list", "island": True, "land_use": ["WHITE"], "sort": "area_desc", "limit": 20},
]


def rows():
    lu, walk = load()["landuse"], [None if x != x else float(x) for x in walk_distance()]
    num = [None if x != x else float(x) for x in lu.GPR_NUM.astype(float)]
    return list(zip(lu.OBJECTID.astype(int).tolist(), lu.LU_DESC, lu.GPR, num, walk, lu.PLN_AREA_N, lu.SUBZONE_N, lu.geometry.to_wkb()))


def stations():
    st = load()["stations"]
    return list(zip(st.STATION, st.geometry.to_wkb()))


def exits():
    ex = load()["exits"]
    return list(zip(ex.STATION, ex.geometry.to_wkb()))


def duckdb_run():
    import duckdb
    import pandas as pd
    con = duckdb.connect()
    con.execute("LOAD spatial")
    con.execute(TABLES.format(geom="geometry"))
    names = ["objectid", "lu_desc", "gpr", "gpr_numeric", "walk_m", "planning_area", "subzone", "wkb"]
    lu = pd.DataFrame(rows(), columns=names)  # noqa: F841  (read by the next statement)
    st = pd.DataFrame(stations(), columns=["station", "wkb"])  # noqa: F841
    con.execute("INSERT INTO mp2025_landuse SELECT * REPLACE (ST_GeomFromWKB(wkb) AS wkb) FROM lu")
    con.execute("INSERT INTO mrt_stations SELECT station, ST_GeomFromWKB(wkb) FROM st")
    ex = pd.DataFrame(exits(), columns=["station", "wkb"])  # noqa: F841
    con.execute("INSERT INTO station_exits SELECT station, ST_GeomFromWKB(wkb) FROM ex")
    return lambda sql: con.execute(sql).fetchall()


def postgis_run(dsn):
    import psycopg
    con = psycopg.connect(dsn, autocommit=True)
    con.execute("CREATE EXTENSION IF NOT EXISTS postgis")
    con.execute("DROP TABLE IF EXISTS mp2025_landuse, mrt_stations, station_exits")
    con.execute(TABLES.format(geom="geometry(Geometry, 3414)"))
    with con.cursor() as cur:
        for table, data in (("mp2025_landuse", rows()), ("mrt_stations", stations()), ("station_exits", exits())):
            with cur.copy(f"COPY {table} FROM STDIN") as copy:
                for r in data:
                    copy.write_row([*r[:-1], _ewkb(r[-1])])
    con.execute(INDEXES)
    con.execute("SET default_transaction_read_only = on")  # from here on nothing can be changed
    try:
        con.execute("DELETE FROM mrt_stations")
    except psycopg.errors.ReadOnlySqlTransaction:
        pass
    else:
        raise SystemExit("this session can write")
    return lambda sql: con.execute(sql).fetchall()


def _ewkb(wkb):
    import shapely
    return shapely.to_wkb(shapely.set_srid(shapely.from_wkb(wkb), 3414), hex=True, include_srid=True)


def close(a, b):
    return abs(a - b) <= 1e-6 * max(1.0, abs(b))


def same(q, got):
    """Does the answer of the database match the answer of the tool?"""
    r = execute(q)
    if q["op"] == "count":
        return got[0][0] == r.value
    if q["op"] == "total_area":
        return close(got[0][0] or 0.0, r.value)
    if q["op"] in ("breakdown", "rank"):
        return [(g[0], g[1]) for g in got] == list(zip(r.table.iloc[:, 0], r.table.parcels)) and \
            all(close(g[2], a) for g, a in zip(got, r.table.area_m2))
    return [g[0] for g in got] == r.table.OBJECTID.tolist() and all(close(g[3], a) for g, a in zip(got, r.table.AREA_M2))


def queries():
    asked = [json.loads(x)["gold"] for f in ("island", "island2", "island3", "island4") for x in (ROOT / "eval" / f"{f}_questions.jsonl").read_text(encoding="utf-8").splitlines()]
    return QUERIES + [q for q in asked if q["op"] != "refuse"]


def main(engine, *dsn):
    run = duckdb_run() if engine == "duckdb" else postgis_run(*dsn)
    qs = [validate(q) for q in queries()]
    bad = [q for q in qs if not same(q, run(to_sql(q)))]
    for q in bad:
        print("DIFFERENT:", json.dumps(q))
    print(f"{engine}: {len(qs) - len(bad)} of {len(qs)} queries give the tool's own answer")
    (ROOT / "results" / f"sql_{engine}.json").write_text(json.dumps({"n_queries": len(qs), "n_same": len(qs) - len(bad)}) + "\n",
                                                        encoding="utf-8", newline="\n")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main(*sys.argv[1:]))
