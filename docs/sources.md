# Sources

The two-area extract was retrieved on 2026-11-11 (SGT) and the whole island on 2026-12-27, through the data.gov.sg download API
(`https://api-open.data.gov.sg/v1/public/api/datasets/<id>/poll-download`). SHA-256 of
each full download is in `data/extract/MANIFEST.json` and `data/island/MANIFEST.json`.

| Layer | data.gov.sg dataset ID | Publisher | Last updated (per data.gov.sg) | Used for |
|---|---|---|---|---|
| Master Plan 2025 Land Use Layer | `d_a8c3546b26712e35021f3a681d0353ae` | URA | 2026-03-25 | parcels, LU_DESC, GPR |
| Master Plan 2025 Planning Area Boundary (No Sea) | `d_2cc750190544007400b2cfd5d7f53209` | URA | 2025-12-29 | planning areas |
| Master Plan 2019 Subzone Boundary (No Sea) (GEOJSON) | `d_8594ae9ff96d0c708bc2af633048edfb` | URA | 2021-09-10 | subzones |
| LTA MRT Station Exit (GEOJSON) | `d_b39d3a0871985372d7e1637193335da5` | LTA | 2026-10-18 (extract), 2026-12-16 (island) | station points |

The first three dates were corrected on 2026-12-23 from `lastUpdatedAt` in the metadata API. The
MRT exit layer was updated between the two downloads.

Dataset pages: `https://data.gov.sg/datasets/<id>/view`.
Metadata API: `https://api-production.data.gov.sg/v2/public/api/datasets/<id>/metadata`.

## Licence

- The Master Plan 2025 Land Use Layer page on data.gov.sg (checked 2026-11-11) states it is
  "Free forever for personal or commercial use, under the Open Data Licence". The same
  wording appears on the Master Plan 2019 Land Use layer page.
- Licence text: Singapore Open Data Licence version 1.0, https://data.gov.sg/open-data-licence
  (checked 2026-11-11). It asks for an attribution notice naming the dataset and date of
  access and linking to the licence. Attribution used here:
  *Contains information from Master Plan 2025 Land Use Layer, Master Plan 2025 Planning Area
  Boundary (No Sea), Master Plan 2019 Subzone Boundary (No Sea) and LTA MRT Station Exit,
  accessed on 2026-11-11 and 2026-12-27 from data.gov.sg, made available under the Singapore Open Data
  Licence version 1.0 (https://data.gov.sg/open-data-licence).*
- The metadata API returns no licence field; the licence statement was read from the
  rendered dataset page only.

## Facts taken from the dataset descriptions

- Master Plan 2025 Land Use Layer: "extracted from the Master Plan 2025 that was gazetted on
  1 Dec 2025" (data.gov.sg description).
- Master Plan 2019 Land Use layer (`d_90d86daa5bfaa371668b84fa5f01424f`) was also downloaded and
  inspected but is not used: the 2025 layer is openly available and newer.

## What I could not verify

- **No Master Plan 2025 subzone layer was found on data.gov.sg.** A scan of the dataset
  catalogue on 2026-11-11 found a 2025 planning-area layer but no 2025 subzone layer, so
  subzones come from Master Plan 2019. Within Bishan and Downtown Core, two parcels fall
  outside every 2019 subzone (blank `SUBZONE_N`). The catalogue scan relied on the public
  listing API, which rate-limited some pages; a 2025 subzone layer could exist under a
  name I did not search for.
- The meaning of the non-numeric GPR codes (`LND`, `EVA`, `SDP`, `NA`) is my reading
  (landed housing, envelope control, subject to detailed planning, not applicable). I did not find
  a field dictionary on data.gov.sg; the metadata API lists the attributes without
  descriptions.
- Distances to any station end at the nearest exit (`data/island/station_exits.parquet`). For a named station the circle is drawn around
  one point, the centroid of the station's exits, not an official station
  location. Half of the exits lie within 63 m of that point and 95% within 181 m; the furthest is 368 m
  away (Bukit Panjang). Woodlands, for example, has exits on both sides of a large interchange.
- I did not check this data against URA's own Master Plan viewer. The layer is described
  as "indicative"; it is not a legal zoning record.
- The extract is cut by each parcel's representative point. Parcels that straddle the
  Bishan or Downtown Core boundary are wholly in or wholly out.

## The whole island (`data/island`)

Downloaded again on 2026-12-27 from the same four datasets and built with `scripts/build_island.py`; the
SHA-256 of each file is in `data/island/MANIFEST.json`. The land-use layer and the 2025 planning areas are
used whole. Changes made to the data: broken shapes repaired, coordinates to 1 cm in SVY21, 25 specks of less than 0.05 m² each left out, new stations named (the
exit file has only codes such as CC30 for them), MRT and LRT exits of one station taken together.

## Walking distances (`data/island/walk.parquet`, `results/walk.json`)

The network comes from OpenStreetMap (BBBike extract of 20 September 2026) through `scripts/build_walk_network.py`: every way that
people may walk on, with the shared foot and cycle paths and the park connectors, cut every 15 m so that a path can be joined
anywhere. Left out: roads tagged as private and open squares. Kept: ways tagged access=no unless they are closed to people on foot. Each of
these moves the share within 800 m by half a point at most (tried once; the script is not kept here). 1,284,676 points are connected. `scripts/build_walk.py` then works out two things:

- **For each parcel** (`walk.parquet`): metres on foot, and in a straight line, from its edge to the nearest station exit. A
  parcel is served by any point of a path within 40 m of its edge; 1,190 parcels have none that close: 403 start from the nearest
  path, and 787, most of them on islands and more than 200 m from any path, have no route (99999), which is beyond every distance.
- **For the land** (`walk.json`): the same two distances from 350,958 points, one every 20 m on land for homes. A parcel can be large
  and only partly near a station, so shares of land are taken from these points and not from parcels. How people get from inside a parcel to
  a path is not mapped, so the walk is worked out in three ways: to the best of the eight nearest points of the network (46% within
  800 m), to the nearest one only (43%), and straight across the own parcel to any path within 40 m of it (53%). A point more than 400 m from
  any path has no route.

622 of the 624 exits are within 80 m of a path and used for the walk. The two others are Marina Bay Exit 4 and Gardens by the Bay Exit 2.
The file has four exits of Marina South, which was not open in December 2026.

- **Checks:** no walk is shorter than the straight line to the same exits. The share of land inside the 800 m circles was worked out a second
  time by cutting the parcels with the circles: 69% both ways. The first version left out the shared paths and counted whole parcels; a review
  found both. A second reviewer worked the shares out again with another program and 60,000 random points: 69.6% in a straight line, and 43% to
  53% on foot under the same choices. A third worked them out with a program of its own, 69.1% and 42.9% to 53.3%.
  Their programs are not in this repository. Nobody has walked the routes.
- **Land that is not laid out yet:** 167 parcels for homes, 1,585 ha, have the code SDP in place of a plot ratio. Some have no streets on the map, so
  today's walk says little about them; the largest part of Sungei Kadut is one. `walk.json` gives the shares without them too: 72% in a straight line and
  about 49% on foot.
- **Limits:** ways through housing estates, void decks and covered walkways that OpenStreetMap lacks make the true walk shorter, by several
  points on land with HDB flats. Fences and gates that are
  not mapped make it longer. Waiting at crossings is not counted.
- **Licence:** © OpenStreetMap contributors. Both files, and the walking distances on the page and in its downloads, are derived from
  OpenStreetMap and are available under the [Open Database License 1.0](https://opendatacommons.org/licenses/odbl/1-0/), not under the MIT licence of the code.
