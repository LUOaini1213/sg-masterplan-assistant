"""The allow-listed query language. Only a validated dict reaches the engine.

A query is a JSON object with these keys and nothing else:
  op            "list" | "count" | "total_area" | "breakdown" | "rank" | "refuse"
  planning_area one planning area in the extract (optional)
  subzone       one subzone in the extract (optional)
  land_use      list of exact Master Plan LU_DESC codes (optional)
  gpr           {"cmp": ">"|">="|"<"|"<="|"=", "value": number} (optional)
  near          {"station": name, "radius_m": 50..2000} (optional): only the land inside the circle counts
  access        {"cmp": "within"|"beyond", "distance_m": 100..5000} (optional): whole parcels, by the straight
                line from the parcel's edge to the nearest MRT or LRT station (the centre of its exits);
                "near an MRT station" without a distance means within 400 m. With "by": "walk" it is the walk
                along the streets to the nearest exit; a minute of walking is 80 m
  island        true: all of Singapore (optional)
  by            "planning_area" | "subzone" (rank only, required): the places to compare
  measure       "area" | "count" (rank only, optional): most land (default) or most parcels. "The most park land" and
                "the most green space" are area; "the most parks" and "the most hotel sites" are count
  sort          "area_desc" | "gpr_desc" (list only, optional)
  limit         1..500 (list and rank only, optional; a list for the whole island needs one)
  reason        text (refuse only)
At least one of planning_area, subzone, near, island is required (a spatial scope). A rank by planning_area
is always for the island; a rank by subzone is for the island or for one planning_area.
"""
from .data import load
from .vocab import LAND_USE_CODES

OPS = {"list", "count", "total_area", "breakdown", "rank", "refuse"}
KEYS = {"op", "planning_area", "subzone", "land_use", "gpr", "near", "access", "island", "by", "measure",
        "sort", "limit", "reason"}
CMPS = {">", ">=", "<", "<=", "="}
SORTS = {"area_desc", "gpr_desc"}
MAX_RADIUS = 2000
MIN_RADIUS = 50
DEFAULT_RADIUS = 400
MIN_ACCESS, MAX_ACCESS = 100, 5000


class QueryError(ValueError):
    pass


def names():
    d = load()
    return (set(d["planning_areas"].PLN_AREA_N), set(d["subzones"].SUBZONE_N),
            set(d["stations"].STATION))


def _station_name(s):
    s = str(s).upper().strip()
    for suffix in (" MRT STATION", " LRT STATION", " STATION", " MRT", " LRT"):
        if s.endswith(suffix):
            s = s[: -len(suffix)]
    return s.strip()


def validate(q):
    if not isinstance(q, dict):
        raise QueryError("query must be an object")
    extra = set(q) - KEYS
    if extra:
        raise QueryError(f"unknown keys: {sorted(extra)}")
    op = q.get("op")
    if op not in OPS:
        raise QueryError(f"op must be one of {sorted(OPS)}")
    if op == "refuse":
        return {"op": "refuse", "reason": str(q.get("reason", ""))[:300]}
    pas, szs, sts = names()
    out = {"op": op}
    if q.get("planning_area") is not None:
        pa = str(q["planning_area"]).upper()
        if pa not in pas:
            raise QueryError(f"planning area not in the data: {pa}")
        out["planning_area"] = pa
    if q.get("subzone") is not None:
        sz = str(q["subzone"]).upper()
        if sz not in szs:
            raise QueryError(f"subzone not in the data: {sz}")
        out["subzone"] = sz
    if q.get("land_use") is not None:
        lu = q["land_use"]
        if not isinstance(lu, list) or not lu:
            raise QueryError("land_use must be a non-empty list")
        lu = sorted({str(x).upper() for x in lu})
        bad = [x for x in lu if x not in LAND_USE_CODES]
        if bad:
            raise QueryError(f"unknown land-use codes: {bad}")
        out["land_use"] = lu
    if q.get("gpr") is not None:
        g = q["gpr"]
        if not isinstance(g, dict) or set(g) != {"cmp", "value"} or g["cmp"] not in CMPS:
            raise QueryError("gpr must be {cmp, value}")
        try:
            v = float(g["value"])
        except (TypeError, ValueError):
            raise QueryError("gpr value must be a number")
        if not 0 <= v <= 30:
            raise QueryError("the plot ratio must be 0 to 30")
        out["gpr"] = {"cmp": g["cmp"], "value": v}
    if q.get("near") is not None:
        n = q["near"]
        if not isinstance(n, dict) or set(n) - {"station", "radius_m"} or "station" not in n:
            raise QueryError("near must be {station, radius_m}")
        st = _station_name(n["station"])
        if st not in sts:
            raise QueryError(f"station not in the data: {st}")
        try:
            r = float(DEFAULT_RADIUS if n.get("radius_m") is None else n["radius_m"])
        except (TypeError, ValueError):
            raise QueryError("radius_m must be a number")
        if not MIN_RADIUS <= r <= MAX_RADIUS:
            raise QueryError(f"the distance around a station must be {MIN_RADIUS} to {MAX_RADIUS} m")
        out["near"] = {"station": st, "radius_m": r}
    if q.get("access") is not None:
        a = q["access"]
        if not isinstance(a, dict) or not {"cmp", "distance_m"} <= set(a) <= {"cmp", "distance_m", "by"} or a["cmp"] not in ("within", "beyond") \
                or a.get("by", "line") not in ("line", "walk"):
            raise QueryError("access must be {cmp: within or beyond, distance_m, by: line or walk}")
        try:
            r = float(a["distance_m"])
        except (TypeError, ValueError):
            raise QueryError("distance_m must be a number")
        if not MIN_ACCESS <= r <= MAX_ACCESS:
            raise QueryError(f"the distance to a station must be {MIN_ACCESS} to {MAX_ACCESS} m")
        if "near" in out:
            raise QueryError("near one station and distance to the nearest station cannot be combined")
        out["access"] = {"cmp": a["cmp"], "distance_m": r} | ({"by": "walk"} if a.get("by") == "walk" else {})
    if q.get("island") is not None:
        if q["island"] is not True or any(k in out for k in ("planning_area", "subzone", "near")):
            raise QueryError("island must be true and stands alone")
        out["island"] = True
    if not any(k in out for k in ("planning_area", "subzone", "near", "island")):
        raise QueryError("a planning area, subzone or MRT station is required")
    if op == "rank":
        if q.get("by") not in ("planning_area", "subzone"):
            raise QueryError("rank needs by: planning_area or subzone")
        if "subzone" in out or "near" in out or (q["by"] == "planning_area" and "planning_area" in out):
            raise QueryError("planning areas are compared for the whole island, and subzones for the island or for one planning area")
        out["by"] = q["by"]
        out["measure"] = q.get("measure") or "area"
        if out["measure"] not in ("area", "count"):
            raise QueryError("measure must be area or count")
    elif q.get("by") is not None or q.get("measure") is not None:
        raise QueryError("by and measure only for rank")
    if q.get("sort") is not None:
        if op != "list" or q["sort"] not in SORTS:
            raise QueryError("sort only for list, one of area_desc/gpr_desc")
        out["sort"] = q["sort"]
    if q.get("limit") is not None:
        if op not in ("list", "rank"):
            raise QueryError("limit only for list and rank")
        try:
            lim = int(q["limit"])
        except (TypeError, ValueError):
            raise QueryError("limit must be an integer")
        if not 1 <= lim <= 500:
            raise QueryError("the number of rows must be 1 to 500")
        out["limit"] = lim
    if op == "list" and "island" in out and "limit" not in out:
        raise QueryError("a list for the whole island needs a number of parcels, e.g. the 20 largest")
    return out


def _s(x):
    return "'" + x.replace("'", "''") + "'"


def to_sql(q):
    """Readable SQL-like rendering of a validated query, shown to the planner."""
    if q["op"] == "refuse":
        return f"-- refused: {q.get('reason', '')}"
    geom = "ST_Intersection(geom, buffer)" if "near" in q else "geom"
    sel = {
        "list": f"objectid, lu_desc, gpr, ST_Area({geom}) AS area_m2",
        "count": "COUNT(*) AS parcels",
        "total_area": f"SUM(ST_Area({geom})) AS area_m2",
        "breakdown": f"lu_desc, COUNT(*) AS parcels, SUM(ST_Area({geom})) AS area_m2",
        "rank": f"{q.get('by')}, COUNT(*) AS parcels, SUM(ST_Area({geom})) AS area_m2",
    }[q["op"]]
    where, head = [], ""
    if "planning_area" in q:
        where.append(f"planning_area = {_s(q['planning_area'])}")
    if "subzone" in q:
        where.append(f"subzone = {_s(q['subzone'])}")
    if "land_use" in q:
        where.append("lu_desc IN (" + ", ".join(_s(x) for x in q["land_use"]) + ")")
    if "gpr" in q:
        where.append(f"gpr_numeric {q['gpr']['cmp']} {q['gpr']['value']:g}"
                     "  -- non-numeric GPR (LND/EVA/SDP) excluded")
    if "near" in q:
        n = q["near"]
        where.append("ST_Intersects(geom, buffer)")
        head = (f"WITH around AS (  -- {n['radius_m']:g} m around {n['station']} station (centre of its exits)\n"
                f"  SELECT ST_Buffer(geom, {n['radius_m']:g}, 16) AS buffer FROM mrt_stations\n"
                f"  WHERE station = {_s(n['station'])})\n")
    if "access" in q:
        a = q["access"]
        where.append(f"walk_m {'<=' if a['cmp'] == 'within' else '>'} {a['distance_m']:g}  -- walk to the nearest station exit, worked out beforehand; 99999 where there is no route"
                     if a.get("by") == "walk" else f"{'NOT ' if a['cmp'] == 'beyond' else ''}EXISTS (SELECT 1 FROM station_exits AS s\n"
                     f"              WHERE ST_DWithin(mp2025_landuse.geom, s.geom, {a['distance_m']:g}))")
    if q["op"] == "rank":
        where.append(f"{q['by']} <> ''  -- a few parcels lie in none")
    sql = f"{head}SELECT {sel}\nFROM mp2025_landuse{', around' if head else ''}  -- EPSG:3414, metres"
    if where:
        sql += "\nWHERE " + "\n  AND ".join(where)
    if q["op"] == "breakdown":
        sql += "\nGROUP BY lu_desc ORDER BY area_m2 DESC"
    elif q["op"] == "rank":
        first, then = ("area_m2", "parcels") if q["measure"] == "area" else ("parcels", "area_m2")
        sql += f"\nGROUP BY {q['by']} ORDER BY {first} DESC, {then} DESC, {q['by']}"
        if "limit" in q:
            sql += f"\nLIMIT {q['limit']}"
    elif q["op"] == "list":
        order = {"area_desc": "area_m2 DESC, objectid",
                 "gpr_desc": "gpr_numeric DESC NULLS LAST, objectid"}.get(q.get("sort"), "objectid")
        sql += f"\nORDER BY {order}"
        if "limit" in q:
            sql += f"\nLIMIT {q['limit']}"
    return sql
