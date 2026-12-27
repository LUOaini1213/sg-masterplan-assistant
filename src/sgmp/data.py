"""Load the committed data (read-only, EPSG:3414 metres)."""
from functools import lru_cache

import geopandas as gpd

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
def load():
    lu = _read("landuse")
    lu["GPR_NUM"] = [gpr_number(v) for v in lu["GPR"]]
    lu["AREA_M2"] = lu.geometry.area
    return {
        "landuse": lu,
        "planning_areas": _read("planning_areas"),
        "subzones": _read("subzones"),
        "stations": _read("mrt_stations"),
    }
