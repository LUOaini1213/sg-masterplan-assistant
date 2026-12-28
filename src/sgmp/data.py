"""Load the committed data (read-only, EPSG:3414 metres)."""
from functools import lru_cache

import geopandas as gpd
import pandas as pd

from .vocab import DATA_DIR


def gpr_number(v):
    """Numeric GPR, or None for non-numeric codes (LND landed, EVA envelope, SDP, NA)."""
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _read(name):
    f = DATA_DIR / f"{name}.parquet"
    return gpd.read_parquet(f) if f.exists() else gpd.read_file(DATA_DIR / f"{name}.geojson")


@lru_cache(maxsize=1)
def covered():
    """All planning areas as one shape. Costs more than a query, so it is made once."""
    return load()["planning_areas"].geometry.union_all()


@lru_cache(maxsize=1)
def station_distance():
    """Metres from the edge of each parcel to the nearest station exit, in a straight line."""
    d = load()
    parcels, exits = d["landuse"].geometry, d["exits"].geometry
    (i, _), dist = exits.sindex.nearest(parcels, return_all=False, return_distance=True)
    return pd.Series(dist, index=parcels.index[i]).reindex(parcels.index)


@lru_cache(maxsize=1)
def walk_distance():
    """Metres on foot from the edge of each parcel to the nearest station exit (scripts/build_walk.py). 99999: no route."""
    w = pd.read_parquet(DATA_DIR / "walk.parquet").set_index("OBJECTID").WALK_M
    return load()["landuse"].OBJECTID.map(w)


@lru_cache(maxsize=1)
def load():
    lu = _read("landuse")
    lu["GPR_NUM"] = [gpr_number(v) for v in lu["GPR"]]
    lu["AREA_M2"] = lu.geometry.area
    return {
        "landuse": lu,
        "planning_areas": _read("planning_areas"),
        "subzones": _read("subzones"),
        "stations": _read("mrt_stations"),
        # the first two-area extract kept only the middle of each station
        "exits": _read("station_exits" if (DATA_DIR / "station_exits.parquet").exists() else "mrt_stations"),
    }
