"""How far is it from every parcel to the nearest station exit, on foot and in a straight line?

python scripts/build_walk.py RAW_DIR NET_DIR      writes data/island/walk.parquet (OBJECTID, WALK_M, LINE_M) and results/walk.json

RAW_DIR has the station exits (docs/sources.md), NET_DIR the walking network of scripts/build_walk_network.py.

A parcel is reached from any point of the network within GATE metres of its edge; the gap is added. A parcel with no path
within REACH metres, such as one on an island, has no route: WALK_M is NO_ROUTE, which is beyond every distance.

results/walk.json is about land, not parcels: points on a grid over all land for homes, each with its own two distances.
A parcel can be large, and only part of it near a station. "without_open" leaves out the parcels with the plot ratio code SDP
(subject to detailed planning): the plan has them for homes, but many are not laid out yet, so the walk on today's streets says little. How people get from inside a parcel to a path is not mapped, so the
walk is worked out in three ways: "walk" joins the best of the eight nearest points of the network, "walk_low" only the
nearest one, and "walk_high" lets people walk straight across their own parcel to any path within GATE metres of it.
"""
import json
import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from build_extract import CRS, IDS, ROOT
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components, dijkstra
from scipy.spatial import cKDTree

STEP = 15        # metres between the points along the edge of a parcel
GATE = 40        # metres from the edge of a parcel to a path that serves it
REACH = 200      # metres to the nearest path, beyond which there is no route
EXIT_GAP = 80    # an exit further than this from any path is not used
NO_ROUTE = 99999
GRID = 20        # metres between the points on land for homes
HOMES = ["RESIDENTIAL", "RESIDENTIAL / INSTITUTION", "RESIDENTIAL WITH COMMERCIAL AT 1ST STOREY", "COMMERCIAL & RESIDENTIAL"]


def network(folder):
    """The largest connected part of the network as (points, matrix)."""
    xy = pd.read_parquet(Path(folder) / "nodes.parquet")[["x", "y"]].to_numpy()
    e = pd.read_parquet(Path(folder) / "edges.parquet")
    e = pd.DataFrame({"u": np.minimum(e.u, e.v), "v": np.maximum(e.u, e.v), "m": e.m})
    e = e[e.u != e.v].groupby(["u", "v"], as_index=False).m.min()  # parallel ways: the shortest
    m = coo_matrix((np.maximum(e.m, 1e-6), (e.u, e.v)), shape=(len(xy), len(xy))).tocsr()
    part = connected_components(m, directed=False)[1]
    keep = np.flatnonzero(part == np.bincount(part).argmax())
    return xy[keep], m[keep][:, keep]


def from_exits(xy, m, exits):
    """Metres on foot from the nearest used exit to every point of the network, and which exits are used."""
    gap, near = cKDTree(xy).query(exits)
    used = gap <= EXIT_GAP
    # one extra point joined to every exit: its distance to a point is the walk from the nearest exit
    first = pd.Series(np.maximum(gap[used], .01)).groupby(near[used]).min()  # two exits at one point: the closer one
    k = len(xy)
    start = coo_matrix((first.to_numpy(), (np.full(len(first), k), first.index)), shape=(k + 1, k + 1))
    m = m.copy()
    m.resize(k + 1, k + 1)
    return dijkstra(m + start.tocsr(), directed=False, indices=k)[:k], used


def on_foot(points, tree, walk, gate, k=8):
    """Metres on foot from points on the ground: the best of the nearest few points of the network within the gate."""
    d, j = tree.query(points, k=[*range(1, k + 1)], workers=-1)
    best = np.where(d <= gate, walk[j] + d, np.inf).min(axis=1)
    return np.where(np.isfinite(best), best, walk[j[:, 0]] + d[:, 0]), d[:, 0]


def across(shapes, xy, parcel, tree, walk):
    """Metres on foot when people may walk straight across their own parcel to any path within GATE metres of it."""
    out = np.full(len(xy), np.inf)
    order = np.argsort(parcel, kind="stable")
    first = np.flatnonzero(np.r_[True, np.diff(parcel[order]) > 0])
    for rows in np.split(order, first[1:]):
        g = shapes[parcel[rows[0]]]
        x0, y0, x1, y1 = g.bounds
        near = np.asarray(tree.query_ball_point([(x0 + x1) / 2, (y0 + y1) / 2], np.hypot(x1 - x0, y1 - y0) / 2 + GATE), dtype=int)
        if len(near):
            near = near[shapely.dwithin(g, shapely.points(tree.data[near]), GATE)]
        for part in np.array_split(rows, max(1, len(rows) * max(len(near), 1) // 4_000_000)):
            if len(near) and len(part):
                d = np.hypot(xy[part, 0][:, None] - tree.data[near, 0], xy[part, 1][:, None] - tree.data[near, 1])
                out[part] = (d + walk[near]).min(axis=1)
    return out


def parcels(lu, exits, tree, walk):
    edge, row = shapely.get_coordinates(shapely.segmentize(lu.geometry.to_numpy(), STEP), return_index=True)
    m, gap = on_foot(edge, tree, walk, GATE)
    best, closest = np.full(len(lu), np.inf), np.full(len(lu), np.inf)
    np.minimum.at(closest, row, gap)
    near = gap <= np.maximum(closest[row], GATE)  # where no path is within the gate, from the nearest one
    np.minimum.at(best, row[near], m[near])
    best[closest > REACH] = NO_ROUTE
    pts = shapely.points(exits)
    line = shapely.distance(lu.geometry.to_numpy(), pts[shapely.STRtree(pts).query_nearest(lu.geometry.to_numpy(), all_matches=False)[1]])
    assert (best >= line - .5).all(), "a walk cannot be shorter than the straight line to the same exits"
    return best, line, closest


def land(lu, exits, tree, walk):
    """The share of the land for homes that is within a distance, in a straight line and on foot."""
    h = lu[lu.LU_DESC.isin(HOMES)].reset_index(drop=True)
    x0, y0, x1, y1 = h.total_bounds
    gx, gy = np.meshgrid(np.arange(x0 + GRID / 2, x1, GRID), np.arange(y0 + GRID / 2, y1, GRID))
    pts = shapely.points(gx.ravel(), gy.ravel())
    at, parcel = shapely.STRtree(h.geometry.to_numpy()).query(pts, predicate="intersects")
    xy = np.c_[gx.ravel(), gy.ravel()][at]
    line = cKDTree(exits).query(xy)[0]
    foot, gap = on_foot(xy, tree, walk, np.inf)
    foot[gap > REACH + 200] = NO_ROUTE  # deep inside a parcel without paths
    low = on_foot(xy, tree, walk, np.inf, k=1)[0]
    low[gap > REACH + 200] = NO_ROUTE
    high = np.minimum(across(h.geometry.to_numpy(), xy, parcel, tree, walk), foot)
    p = pd.DataFrame({"area": h.PLN_AREA_N.to_numpy()[parcel], "open": (h.GPR == "SDP").to_numpy()[parcel], "line": line, "walk": np.maximum(foot, line),
                      "walk_low": np.maximum(low, line), "walk_high": np.maximum(high, line)})
    ha = h.assign(ha=h.geometry.area / 1e4).groupby("PLN_AREA_N").ha.sum()

    def share(q, c, m):
        return round(float((q[c] <= m).mean()), 4)
    total = float(ha.sum())
    lost = (p.line <= 800) & (p.walk > 800)
    planned = p[~p.open]  # without the sites whose plot ratio is still open: many have no streets on the map yet
    return {
        "homes_ha": round(total), "points": len(p), "grid_m": GRID,
        "within": {str(m): {c: share(p, c, m) for c in ("line", "walk", "walk_low", "walk_high")} for m in (400, 800, 1200)},
        "looks_near_ha": round(float(lost.mean()) * total), "looks_near": round(float(lost.mean()), 3),
        "of_that_line_over_600": round(float((p.line[lost] > 600).mean()), 3), "of_that_800_to_1000": round(float((p.walk[lost] <= 1000).mean()), 3),
        "open_ha": round(float(h.geometry.area[h.GPR == "SDP"].sum() / 1e4)), "open_parcels": int((h.GPR == "SDP").sum()),
        "without_open": {c: share(planned, c, 800) for c in ("line", "walk", "walk_low", "walk_high")},
        "median_detour": round(float((p.walk / p.line)[(p.line > 300) & (p.walk < NO_ROUTE)].median()), 2),
        "areas": [{"area": a, "ha": round(float(ha[a]), 1), "line": share(q, "line", 800), "walk": share(q, "walk", 800),
                   "walk_low": share(q, "walk_low", 800), "walk_high": share(q, "walk_high", 800),
                   "open": round(float(q.open.mean()), 3)}
                  for a, q in p.groupby("area") if a]}


def main(raw, net, only_print=False):
    xy, m = network(net)
    ex = gpd.read_file(Path(raw) / f"{IDS['mrt_exit']}.geojson").to_crs(CRS)
    exits = np.c_[ex.geometry.x, ex.geometry.y]
    walk, used = from_exits(xy, m, exits)
    tree = cKDTree(xy)
    lu = gpd.read_parquet(ROOT / "data" / "island" / "landuse.parquet")
    out = land(lu, exits, tree, walk)
    if not only_print:
        best, line, closest = parcels(lu, exits, tree, walk)
        pd.DataFrame({"OBJECTID": lu.OBJECTID, "WALK_M": best.round(1), "LINE_M": line.round(1)}).to_parquet(
            ROOT / "data" / "island" / "walk.parquet", compression="zstd", index=False)
        names = ex.STATION_NA + " " + ex.EXIT_CODE if "EXIT_CODE" in ex else ex.iloc[:, 0].astype(str)
        out |= {"network_points": len(xy), "exits": len(ex), "exits_used": int(used.sum()), "exits_not_used": sorted(names[~used].tolist()),
                "no_path_within_gate": int((closest > GATE).sum()), "no_route": int((closest > REACH).sum())}
        (ROOT / "results" / "walk.json").write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8", newline="\n")
    print({k: v for k, v in out.items() if k != "areas"})
    big = sorted((a for a in out["areas"] if a["ha"] >= 200), key=lambda a: a["walk"] - a["line"])
    print(*big[:9], "...", *big[-3:], sep="\n")


if __name__ == "__main__":
    main(*sys.argv[1:3], only_print="--print" in sys.argv)
