"""Build data/island (every planning area) from the full data.gov.sg downloads.

Usage: python scripts/build_island.py RAW_DIR      (the files of docs/sources.md, named <dataset_id>.geojson)

The two-area extract in data/extract stays as it is: the first two question sets were made for it.
"""
import json
import sys
from pathlib import Path

import geopandas as gpd
import shapely
from build_extract import CRS, IDS, ROOT, sha256

OUT = ROOT / "data" / "island"
# In the exit file of 2026 some new stations have only their code. Names from LTA's network map.
STATION_CODES = {
    "CC9": "PAYA LEBAR", "CC30": "KEPPEL", "CC31": "CANTONMENT", "CC32": "PRINCE EDWARD ROAD",
    "DT4": "HUME", "DT18": "TELOK AYER", "DT36": "XILIN", "DT37 / TE31": "SUNGEI BEDOK",
    "NE18": "PUNGGOL COAST", "TE30": "BEDOK SOUTH",
}


def station_names(raw):
    """'PUNGGOL MRT STATION', 'PUNGGOL LRT STATION' and 'CC9' to the name people use."""
    return raw.replace(STATION_CODES).str.replace(r"\s+(MRT|LRT) STATION$", "", regex=True)


def repaired(g):
    """Valid shapes on a 1 cm grid. Returns the shapes and how many were broken in the source."""
    broken = ~g.is_valid
    g = g.copy()
    g[broken] = shapely.make_valid(g[broken].values)
    return gpd.GeoSeries(shapely.set_precision(g.to_numpy(), 0.01), index=g.index, crs=g.crs), int(broken.sum())


def main(raw):
    raw = Path(raw)
    f = {k: raw / f"{v}.geojson" for k, v in IDS.items()}
    pa = gpd.read_file(f["planning_area"]).to_crs(CRS)[["PLN_AREA_N", "REGION_N", "geometry"]]
    sz = gpd.read_file(f["subzone"]).to_crs(CRS)[["SUBZONE_N", "PLN_AREA_N", "geometry"]]
    lu = gpd.read_file(f["landuse"]).to_crs(CRS).rename(columns={"SHAPE.AREA": "SHAPE_AREA"})
    lu["geometry"], broken = repaired(lu.geometry)
    specks = lu[lu.geometry.is_empty]  # leftovers of the drawing, smaller than the 1 cm grid can hold
    lu = lu[~lu.geometry.is_empty].reset_index(drop=True)
    rp = gpd.GeoDataFrame(geometry=lu.representative_point(), crs=CRS)
    for g, col in ((pa, "PLN_AREA_N"), (sz, "SUBZONE_N")):
        j = gpd.sjoin(rp, g[[col, "geometry"]], predicate="within", how="left")
        lu[col] = j[~j.index.duplicated()][col].fillna("")
    lu = lu[["OBJECTID", "LU_DESC", "GPR", "PLN_AREA_N", "SUBZONE_N", "SHAPE_AREA", "geometry"]].sort_values("OBJECTID")
    ex = gpd.read_file(f["mrt_exit"]).to_crs(CRS)
    ex["STATION"] = station_names(ex.STATION_NA)
    exits = ex.assign(KIND=ex.STATION_NA.str.extract(r"(MRT|LRT) STATION$")[0].fillna("MRT"))[["STATION", "KIND", "geometry"]].sort_values(["STATION", "KIND"], kind="stable")
    st = ex.dissolve("STATION").centroid.rename("geometry").reset_index()
    st = gpd.GeoDataFrame(st, geometry="geometry", crs=CRS)[["STATION", "geometry"]].sort_values("STATION")
    OUT.mkdir(parents=True, exist_ok=True)
    for name, g in (("landuse", lu), ("planning_areas", pa), ("subzones", sz), ("mrt_stations", st), ("station_exits", exits)):
        g.reset_index(drop=True).to_parquet(OUT / f"{name}.parquet", compression="zstd", compression_level=15)
    manifest = {
        "planning_areas_in_extract": sorted(pa.PLN_AREA_N),
        "all_planning_area_names_mp2025": sorted(pa.PLN_AREA_N),
        "crs": f"EPSG:{CRS}",
        "parcel_assignment": "parcel representative point within MP2025 planning area / MP2019 subzone",
        "station_point": "centroid of the station's LTA exit points, MRT and LRT exits together",
        "counts": {"landuse": len(lu), "planning_areas": len(pa), "subzones": len(sz), "mrt_stations": len(st), "station_exits": len(exits)},
        "broken_shapes_repaired": broken,
        "specks_left_out": len(specks),
        "largest_speck_m2": round(float(specks.SHAPE_AREA.max()), 3) if len(specks) else 0,
        "parcels_in_no_planning_area": int((lu.PLN_AREA_N == "").sum()),
        "parcels_in_no_subzone": int((lu.SUBZONE_N == "").sum()),
        "source_sha256": {k: sha256(p) for k, p in f.items()},
        "dataset_ids": IDS,
    }
    (OUT / "MANIFEST.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in manifest.items() if isinstance(v, int) or k == "counts"}))


if __name__ == "__main__":
    main(sys.argv[1])
