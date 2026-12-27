"""How far is it on foot from every parcel to the nearest station exit?

python scripts/build_walk.py RAW_DIR NODES.parquet EDGES.parquet      writes data/island/walk.parquet

RAW_DIR has the station exits (docs/sources.md). The walking network is made from OpenStreetMap by
src/walk_network.py of github.com/LUOaini1213/sg-bus-network-monitor (BBBike extract of 20 September 2026):
nodes (node, x, y in SVY21) and edges (u, v, length_m).

A parcel is reached from any point of the network within GATE metres of its edge; the gap is added.
OpenStreetMap lacks many covered walkways and void decks, so the true walk is often a little shorter.
"""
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
EXIT_GAP = 80    # an exit further than this from any path is not used


def network(nodes, edges):
    """The largest connected part of the network as (points, matrix)."""
    n = pd.read_parquet(nodes)
    e = pd.read_parquet(edges)
    at = pd.Series(np.arange(len(n)), index=n.node)
    u, v = at.loc[e.u].to_numpy(), at.loc[e.v].to_numpy()
    lo, hi = np.minimum(u, v), np.maximum(u, v)
    e = pd.DataFrame({"u": lo, "v": hi, "m": e.length_m.to_numpy()}).groupby(["u", "v"], as_index=False).m.min()  # parallel ways: the shortest
    e = e[e.u != e.v]
    m = coo_matrix((np.maximum(e.m, 1e-6), (e.u, e.v)), shape=(len(n), len(n))).tocsr()
    part = connected_components(m, directed=False)[1]
    keep = np.flatnonzero(part == np.bincount(part).argmax())
    return n[["x", "y"]].to_numpy()[keep], m[keep][:, keep]


def main(raw, nodes, edges):
    xy, m = network(nodes, edges)
    ex = gpd.read_file(Path(raw) / f"{IDS['mrt_exit']}.geojson").to_crs(CRS)
    tree = cKDTree(xy)
    gap, near = tree.query(np.c_[ex.geometry.x, ex.geometry.y])
    used = gap <= EXIT_GAP
    # one extra node joined to every exit: its distance to a node is the walk from the nearest exit
    k = len(xy)
    start = coo_matrix((np.maximum(gap[used], .01), (np.full(used.sum(), k), near[used])), shape=(k + 1, k + 1))
    m.resize(k + 1, k + 1)
    walk = dijkstra(m + start.tocsr(), directed=False, indices=k)[:k]
    lu = gpd.read_parquet(ROOT / "data" / "island" / "landuse.parquet")
    # points along the edge of every parcel, and for each the closest few points of the network
    edge, row = shapely.get_coordinates(shapely.segmentize(lu.geometry.to_numpy(), STEP), return_index=True)
    best, reached = np.full(len(lu), np.inf), np.zeros(len(lu), bool)
    d, j = tree.query(edge, k=5, workers=-1)
    total = np.where(d <= GATE, walk[j] + d, np.inf).min(axis=1)
    np.minimum.at(best, row, total)
    reached[row[d[:, 0] <= GATE]] = True
    lost = ~reached[row]  # no path within reach of the parcel: from the nearest one, however far
    np.minimum.at(best, row[lost], walk[j[lost, 0]] + d[lost, 0])
    far = ~reached
    out = pd.DataFrame({"OBJECTID": lu.OBJECTID, "WALK_M": np.where(np.isfinite(best), best.round(1), np.nan)})
    out.to_parquet(ROOT / "data" / "island" / "walk.parquet", compression="zstd", index=False)
    print(f"{len(xy):,} points in the network; {used.sum()} of {len(ex)} exits used; {far.sum()} parcels without a path within {GATE} m; "
          f"{np.isnan(out.WALK_M).sum()} out of reach")


if __name__ == "__main__":
    main(*sys.argv[1:])
