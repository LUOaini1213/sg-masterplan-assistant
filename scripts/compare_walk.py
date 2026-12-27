"""How much land for homes is near a station, in a straight line and on foot?

python scripts/compare_walk.py RAW_DIR      writes results/walk.json (RAW_DIR has the station exits, docs/sources.md)

Both distances start at the edge of the parcel and end at the nearest station exit, so the only difference is the way
between them. The tool's own straight line ends at the middle of the exits and is given as well.
"""
import json
import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from build_extract import IDS, ROOT

HOMES = ["RESIDENTIAL", "RESIDENTIAL / INSTITUTION", "RESIDENTIAL WITH COMMERCIAL AT 1ST STOREY", "COMMERCIAL & RESIDENTIAL"]


def nearest(parcels, points):
    points = np.asarray(points)
    return shapely.distance(parcels, points[shapely.STRtree(points).query_nearest(parcels, all_matches=False)[1]])


def main(raw):
    data = ROOT / "data" / "island"
    lu = gpd.read_parquet(data / "landuse.parquet")
    stations = gpd.read_parquet(data / "mrt_stations.parquet")
    exits = gpd.read_file(Path(raw) / f"{IDS['mrt_exit']}.geojson").to_crs(lu.crs)
    g = lu.geometry.to_numpy()
    d = pd.DataFrame({"area": lu.PLN_AREA_N, "use": lu.LU_DESC, "m2": lu.geometry.area, "centre": nearest(g, stations.geometry),
                      "line": nearest(g, exits.geometry), "walk": lu.OBJECTID.map(pd.read_parquet(data / "walk.parquet").set_index("OBJECTID").WALK_M)})
    assert (d.walk >= d.line - .5).all(), "a walk cannot be shorter than the straight line to the same exits"
    h = d[d.use.isin(HOMES)]

    def share(x, c, m):
        return round(float(x.m2[x[c] <= m].sum() / x.m2.sum()), 4)
    by = pd.DataFrame([{"area": a, "ha": round(x.m2.sum() / 1e4), "line": share(x, "line", 800), "walk": share(x, "walk", 800)}
                       for a, x in h.groupby("area") if x.m2.sum() >= 2e6])
    by = by.assign(gap=by.line - by.walk).sort_values("gap", ascending=False).drop(columns="gap")
    out = {"homes_ha": round(h.m2.sum() / 1e4),
           "within": {str(m): {c: share(h, c, m) for c in ("centre", "line", "walk")} for m in (400, 800, 1200)},
           "looks_near_ha": round(h.m2[(h.line <= 800) & (h.walk > 800)].sum() / 1e4),
           "median_detour": round(float((h.walk / h.line)[h.line > 300].median()), 2), "areas": by.to_dict("records")}
    (ROOT / "results" / "walk.json").write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8", newline="\n")
    print({k: v for k, v in out.items() if k != "areas"}, out["areas"][:5])
    ends = stations.set_index("STATION").geometry
    names = exits.assign(at=nearest(exits.geometry.to_numpy(), stations.geometry))
    print("exit to the nearest station centre: median", round(names["at"].median()), "m, 95% within", round(names["at"].quantile(.95)), "m, largest", round(names["at"].max()), "m;", len(ends), "stations")


if __name__ == "__main__":
    main(sys.argv[1])
