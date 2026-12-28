"""The walking network of Singapore from an OpenStreetMap extract.

python scripts/build_walk_network.py Singapore.osm.gz OUT_DIR      writes nodes.parquet (x, y in SVY21) and edges.parquet (u, v, m)

Kept: every highway that people may walk on. Left out: motorways, bus guideways, roads that are planned, under
construction or gone, areas, and ways tagged foot=no, access=private or service=private. Cycleways are kept when
they are open to people on foot (foot = designated, yes or permissive), as nearly all of Singapore's shared paths
and park connectors are. Long pieces are cut every STEP metres, so that a path can be joined anywhere along it.
"""
import gzip
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from lxml import etree
from pyproj import Transformer

STEP = 15
CLOSED = re.compile(r"abandoned|bus_guideway|construction|motor|no|planned|platform|proposed|raceway|razed")


def walkable(tags):
    h = tags.get("highway")
    if not h or CLOSED.search(h) or tags.get("area") == "yes" or tags.get("service") == "private" or tags.get("access") == "private":
        return False
    if h == "cycleway":
        return tags.get("foot") in ("designated", "yes", "permissive") and tags.get("access") != "no"
    return tags.get("foot") != "no"


def elements(path, tag):
    with gzip.open(path, "rb") as f:
        for _, el in etree.iterparse(f, events=("end",), tag=tag):
            yield el
            el.clear()
            while el.getprevious() is not None:
                del el.getparent()[0]


def main(source, out):
    pairs, shared = [], 0
    for el in elements(source, "way"):
        tags = {t.get("k"): t.get("v") for t in el.iterfind("tag")}
        if walkable(tags):
            refs = [int(n.get("ref")) for n in el.iterfind("nd")]
            pairs.extend(zip(refs[:-1], refs[1:]))
            shared += tags["highway"] == "cycleway"
    needed, rows = {i for p in pairs for i in p}, []
    for el in elements(source, "node"):
        i = int(el.get("id"))
        if i in needed:
            rows.append((i, float(el.get("lon")), float(el.get("lat"))))
    at = pd.DataFrame(rows, columns=["node", "lon", "lat"])
    x, y = Transformer.from_crs(4326, 3414, always_xy=True).transform(at.lon.values, at.lat.values)
    no = pd.Series(np.arange(len(at)), index=at.node)
    e = pd.DataFrame(pairs, columns=["u", "v"])
    e = e[e.u.isin(no.index) & e.v.isin(no.index)]
    u, v = no.loc[e.u].to_numpy(), no.loc[e.v].to_numpy()
    m = np.hypot(x[u] - x[v], y[u] - y[v])
    # cut long pieces: k parts give k - 1 new points
    k = np.maximum(np.ceil(m / STEP).astype(int), 1)
    new = int((k - 1).sum())
    first = len(x) + np.concatenate([[0], np.cumsum(k - 1)[:-1]])
    row = np.repeat(np.arange(len(k)), k)
    part = np.arange(len(row)) - np.repeat(np.concatenate([[0], np.cumsum(k)[:-1]]), k)
    start = np.where(part == 0, u[row], first[row] + part - 1)
    end = np.where(part == k[row] - 1, v[row], first[row] + part)
    inner = part < k[row] - 1
    share = (part[inner] + 1) / k[row][inner]
    nx = x[u[row[inner]]] + share * (x[v[row[inner]]] - x[u[row[inner]]])
    ny = y[u[row[inner]]] + share * (y[v[row[inner]]] - y[u[row[inner]]])
    assert len(nx) == new
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    pd.DataFrame({"x": np.concatenate([x, nx]), "y": np.concatenate([y, ny])}).to_parquet(out / "nodes.parquet", index=False)
    pd.DataFrame({"u": start, "v": end, "m": (m / k)[row]}).to_parquet(out / "edges.parquet", index=False)
    print(f"{len(e):,} pieces, {m.sum() / 1000:,.0f} km; {shared:,} shared paths; {len(x):,} mapped points and {new:,} added")


if __name__ == "__main__":
    main(*sys.argv[1:])
