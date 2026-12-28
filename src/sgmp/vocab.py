"""Fixed vocabulary: land-use codes, synonym groups and data metadata."""
import json
import os
from pathlib import Path

# "island": all 55 planning areas. "extract": Bishan and Downtown Core, which the first two question sets use.
DATA_SET = os.environ.get("SGMP_DATA", "island")
DATA_DIR = Path(__file__).resolve().parents[2] / "data" / DATA_SET
MANIFEST = json.loads((DATA_DIR / "MANIFEST.json").read_text(encoding="utf-8"))

DATA_VINTAGE = ("URA Master Plan 2025 Land Use Layer (gazetted 1 Dec 2025), "
                "data.gov.sg d_a8c3546b26712e35021f3a681d0353ae")
COVERAGE = MANIFEST["planning_areas_in_extract"]
ALL_PLANNING_AREAS = MANIFEST["all_planning_area_names_mp2025"]
WHOLE_ISLAND = len(COVERAGE) == len(ALL_PLANNING_AREAS)
COVERAGE_TEXT = "all planning areas" if WHOLE_ISLAND else " and ".join(COVERAGE) + " only"

LAND_USE_CODES = [
    "AGRICULTURE", "BEACH AREA", "BUSINESS 1", "BUSINESS 1 - WHITE", "BUSINESS 2",
    "BUSINESS 2 - WHITE", "BUSINESS PARK", "BUSINESS PARK - WHITE", "CEMETERY",
    "CIVIC & COMMUNITY INSTITUTION", "COMMERCIAL", "COMMERCIAL & RESIDENTIAL",
    "COMMERCIAL / INSTITUTION", "EDUCATIONAL INSTITUTION", "HEALTH & MEDICAL CARE",
    "HOTEL", "LIGHT RAPID TRANSIT", "MASS RAPID TRANSIT", "OPEN SPACE", "PARK",
    "PLACE OF WORSHIP", "PORT / AIRPORT", "RESERVE SITE", "RESIDENTIAL",
    "RESIDENTIAL / INSTITUTION", "RESIDENTIAL WITH COMMERCIAL AT 1ST STOREY", "ROAD",
    "SPECIAL USE", "SPORTS & RECREATION", "TRANSPORT FACILITIES", "UTILITY", "WATERBODY",
    "WHITE",
]

# Documented meaning of plain-English zoning words. Longer phrases are matched first.
LAND_USE_GROUPS = [
    ("business park", ["BUSINESS PARK"]),
    ("business white", ["BUSINESS 1 - WHITE", "BUSINESS 2 - WHITE", "BUSINESS PARK - WHITE"]),
    ("business 1", ["BUSINESS 1"]),
    ("b1", ["BUSINESS 1"]),
    ("business 2", ["BUSINESS 2"]),
    ("b2", ["BUSINESS 2"]),
    ("industrial", ["BUSINESS 1", "BUSINESS 2"]),
    ("business", ["BUSINESS 1", "BUSINESS 2", "BUSINESS PARK"]),
    ("white", ["WHITE"]),
    # "Commercial & Residential" is read in parser_rules.py: with "and" it means two zones
    ("mixed use", ["COMMERCIAL & RESIDENTIAL", "RESIDENTIAL WITH COMMERCIAL AT 1ST STOREY"]),
    ("residential with commercial", ["RESIDENTIAL WITH COMMERCIAL AT 1ST STOREY"]),
    ("residential with shop", ["RESIDENTIAL WITH COMMERCIAL AT 1ST STOREY"]),
    ("all types of residential", ["RESIDENTIAL", "RESIDENTIAL / INSTITUTION",
                         "RESIDENTIAL WITH COMMERCIAL AT 1ST STOREY", "COMMERCIAL & RESIDENTIAL"]),
    ("homesland", ["RESIDENTIAL", "RESIDENTIAL / INSTITUTION",
                         "RESIDENTIAL WITH COMMERCIAL AT 1ST STOREY", "COMMERCIAL & RESIDENTIAL"]),
    ("residential", ["RESIDENTIAL"]),
    ("housing", ["RESIDENTIAL"]),
    ("commercial", ["COMMERCIAL"]),
    ("hotel", ["HOTEL"]),
    ("park", ["PARK"]),
    ("green", ["PARK", "OPEN SPACE"]),
    ("open space", ["OPEN SPACE"]),
    ("school", ["EDUCATIONAL INSTITUTION"]),
    ("educational", ["EDUCATIONAL INSTITUTION"]),
    ("place of worship", ["PLACE OF WORSHIP"]),
    ("worship", ["PLACE OF WORSHIP"]),
    ("civic", ["CIVIC & COMMUNITY INSTITUTION"]),
    ("community", ["CIVIC & COMMUNITY INSTITUTION"]), ("communities", ["CIVIC & COMMUNITY INSTITUTION"]),
    ("health", ["HEALTH & MEDICAL CARE"]),
    ("medical", ["HEALTH & MEDICAL CARE"]),
    ("utility", ["UTILITY"]),
    ("utilities", ["UTILITY"]),
    ("reserve site", ["RESERVE SITE"]),
    ("road", ["ROAD"]),
    ("waterbody", ["WATERBODY"]),
    ("sports", ["SPORTS & RECREATION"]),
    ("transport facility", ["TRANSPORT FACILITIES"]),
    # what people call the places that stand on such land; the answer names the zone, not the building
    ("church", ["PLACE OF WORSHIP"]), ("mosque", ["PLACE OF WORSHIP"]), ("temple", ["PLACE OF WORSHIP"]),
    ("hospital", ["HEALTH & MEDICAL CARE"]), ("clinic", ["HEALTH & MEDICAL CARE"]), ("polyclinic", ["HEALTH & MEDICAL CARE"]),
    ("golf", ["SPORTS & RECREATION"]), ("stadium", ["SPORTS & RECREATION"]),
    ("office", ["COMMERCIAL"]), ("shopping", ["COMMERCIAL"]), ("mall", ["COMMERCIAL"]),
    ("university", ["EDUCATIONAL INSTITUTION"]), ("universities", ["EDUCATIONAL INSTITUTION"]), ("kindergarten", ["EDUCATIONAL INSTITUTION"]),
    ("factory", ["BUSINESS 1", "BUSINESS 2"]), ("factories", ["BUSINESS 1", "BUSINESS 2"]), ("warehouse", ["BUSINESS 1", "BUSINESS 2"]), ("airport", ["PORT / AIRPORT"]),
    ("port", ["PORT / AIRPORT"]), ("industry", ["BUSINESS 1", "BUSINESS 2"]), ("industries", ["BUSINESS 1", "BUSINESS 2"]),
    ("industrial park", ["BUSINESS 1", "BUSINESS 2"]), ("industrial estate", ["BUSINESS 1", "BUSINESS 2"]),
    ("healthcare", ["HEALTH & MEDICAL CARE"]), ("health care", ["HEALTH & MEDICAL CARE"]), ("education", ["EDUCATIONAL INSTITUTION"]),
    ("sport", ["SPORTS & RECREATION"]), ("farm", ["AGRICULTURE"]), ("agricultural", ["AGRICULTURE"]), ("cemeteries", ["CEMETERY"]),
    ("water body", ["WATERBODY"]), ("water bodies", ["WATERBODY"]), ("waterbodies", ["WATERBODY"]), ("beach", ["BEACH AREA"]),
    ("reserve land", ["RESERVE SITE"]), ("religious", ["PLACE OF WORSHIP"]), ("greenery", ["PARK", "OPEN SPACE"]),
    ("railuse", ["MASS RAPID TRANSIT", "LIGHT RAPID TRANSIT"]),
    # these look like a land use and are not one: taken as a whole, so that "car park" is not read as "park", and reported
    ("nature reserve", []), ("car park", []), ("science park", []), ("office park", []), ("park connector", []),
]
