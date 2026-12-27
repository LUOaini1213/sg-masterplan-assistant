"""Plain-English question -> allow-listed query, by fixed rules.

No model, no network. Every rule is written down here so a planner can see why a question was read the way it was.

The question is read once, from left to right through the steps of read(). A step takes the words that it uses out of
the text. What is left at the end is not needed for grammar only: every other word, number or sign, in any script, is
reported, so that a condition is never dropped without a word. The page follows the same steps (web/src/reader.ts)
with the lists below, which it gets from rules.json.
"""
import re
import unicodedata
from functools import lru_cache

from .dsl import DEFAULT_RADIUS, QueryError, names, validate
from .vocab import ALL_PLANNING_AREAS, COVERAGE, COVERAGE_TEXT, LAND_USE_CODES, LAND_USE_GROUPS, WHOLE_ISLAND

UNSAFE = [
    r"\b(drop|delete|insert|update|alter|truncate|grant|exec|execute|attach|pragma)\b",
    r";", r"--", r"\bignore\b.*\binstructions?\b", r"\bselect\b.*\bfrom\b",
    r"\b(rezone|modify|change|edit|remove|overwrite|set(?! (?:aside|apart)))\b",
]
OUT_OF_SCOPE = [
    r"\bprices?\b", r"\bpsf\b", r"\bcosts?\b", r"\brents?\b", r"\bown(s|er|ers|ership)?\b",
    r"\bpopulation\b", r"\bresidents\b", r"\bweather\b", r"\btraffic\b(?! (?:impact|study|studies|assessment|survey|report)\b)", r"\bforecast\b",
    r"\bwill\b", r"\bnext master plan\b", r"\b20[3-9]\d\b", r"\btenants?\b", r"\bvaluation\b",
    r"\btransactions?\b", r"\bworth\b", r"\bvalued?\b", r"\b(?:building )?heights?\b", r"\b(?:tall|taller|tallest|storeys|floors)\b|\b\d+ storey\b",
    r"\b(?:gross )?floor (?:areas?|spaces?)\b|\bgfa\b", r"\bbus (?:stops?|services?|routes?|lanes?)\b",
    r"\bpeople\b", r"\blive\b", r"\bhouseholds?\b", r"\bper (person|capita|resident|head|household)\b",
]
HOMES = r"\b(hdb|homes|flats|houses|apartments|condos?|condominiums?|dwellings?|(?:housing|dwelling|residential) units?)\b"
NUM = r"(\d+(?:\.\d+)?)"
NUMBER_WORDS = {w: str(i) for i, w in enumerate(
    "one two three four five six seven eight nine ten".split(), 1)} | {"fifteen": "15", "twenty": "20", "fifty": "50"}


@lru_cache(maxsize=4096)
def norm(text):
    """One spelling for "People's Park", "Peoples Park", "One-North" and "Lakeside (Business)"."""
    text = re.sub(r"['\u2019`]", "", text.lower()).replace("&", " and ")
    return " ".join(re.sub(r"[-()/]", " ", text).split())


# Everyday words for one kind of place in a zone that holds several kinds: said in a note
PART_OF_A_ZONE = ["church", "mosque", "temple", "hospital", "clinic", "polyclinic", "golf", "stadium", "university", "universities", "kindergarten", "office", "shopping", "mall",
                  "factory", "factories", "warehouse", "airport", "port", "farm"]
# Two subzones are called PARK and PORT. In a question about zoning these words are land uses,
# so they count as places only in "Park subzone" and "Port subzone".
ZONING_WORDS = {"park", "port"}
# Names of places that are also everyday words: "museum sites in Singapore" does not mean the Museum planning area.
LRT_TOWNS = {"BUKIT PANJANG", "CHOA CHU KANG", "PUNGGOL", "SENGKANG"}  # here "an MRT station" and "a station" differ
COMMON_WORDS = ["boulevard", "cove", "expo", "garden", "museum", "nature reserve", "pending", "plantation",
                "promenade", "shipyard", "stadium"]
# Everyday words first come from vocab.py; every code can also be asked for by its own name. "Commercial & Residential"
# is one zone, but "commercial and residential" are two: only the first spelling, or "mixed use", means the zone.
MIXED = "commercialresidential"
_TAKEN = {w for w, _ in LAND_USE_GROUPS} | {"commercial and residential"}
PHRASES = sorted(LAND_USE_GROUPS + [(MIXED, ["COMMERCIAL & RESIDENTIAL"])]
                 + [(norm(c), [c]) for c in LAND_USE_CODES if norm(c) not in _TAKEN], key=lambda x: -len(x[0]))
USE = r"(?:" + "|".join(re.escape(p) for p, _ in PHRASES) + r")(?:s|es)?\b"

_MORE, _LESS = r"(?:greater|more|higher|larger|bigger)", r"(?:less|lower|smaller|fewer)"
CMP_WORDS = (r"(?:at least|at most|no less than|no more than|up to|over|above|under|below|exceeding|"
             r"(?:more|less|greater|higher|lower|larger|bigger|smaller) than|[<>]=?)")
# Other spellings of the same question. Applied first, in this order, to the question in lower case.
TIDY = [
    (r"\bno\.? of\b", "number of"), (r"\bresi\b", "residential"), (r"\bagri\b", "agriculture"), (r"\bsg\b", "singapore"),
    (r"\b((?:mrt|lrt|train)(?: station)?|station) exits?\b", r"\1"),
    (r"\bnear (?:(?:an?|any|the) )?(?:mrt|lrt|train)?(?: ?stations?)? ?[(,] ?within (\d+(?:\.\d+)? ?k?m)\b\)?", r"within \1 of a station"),
    (r"\b(within|under|less than|more than|over|beyond) an? (?=\d+(?:\.\d+)?[ -]?(?:m|km|met(?:re|er)s?|kilomet(?:re|er)s?)\b)", r"\1 "),
    (r"['`\u2018\u2019]", ""),
    (r"\b(?:can|could|would|will) you(?: please)?\b|\b(?:can|could|may) i (?:please )?(?:see|get|have|know)\b|\bi(?:d| would)? (?:like|want|need) (?:to (?:see|know|have|get|find)|the|a list of)\b", " "),
    (r"(?<![\d.])\.(?=\d)", "0."), (r"\bmix(?:ed)?[- ]?use\b", "mixed use"), (r"\bparklands?\b", "park land"),
    (r"\bcommercial\s*[/-]\s*residential\b|\bresidential\s*[/-]\s*commercial\b", "commercial and residential"),
    (r"\s+/\s+institution\b", "/institution"), (r"\s+/\s+", ", "),
    (r">\s*(?=\d+(?:\.\d+)?\s*(?:m|km|met|kilo))", " more than "), (r"<\s*(?=\d+(?:\.\d+)?\s*(?:m|km|met|kilo))", " less than "),
    (r"\b(\d+(?:\.\d+)?)\s*(m|km)\s*\+", r"at least \1 \2"),
    (r"\b(?:zoned|used|land|reserved|taken up|set aside) (?:for|by|as) (?:the )?(?:mrt|lrt|rail|railway|trains?)\b", "railuse"),
    (r"(\d),(?=\d{3}(?!\d))", r"\1"),                                                                  # 1,200 m
    (r"^\W*for (?:business|school|work)\s*[:,]", " "), (r"\bw/o\b", "without"), (r"\bunder (?:the )?(?:ura )?master plan\b", "master plan"), (r"\bmp ?(\d\d)\b", r"master plan 20\1"),
    (r"m\u00b2", "m2"), (r"\bsquare kilomet(?:re|er)s?\b|\bsq\.? ?km\b|\bkm2\b", "hectares"),
    (r"\bsq(?:uare)?\.?\s*(?:m|mtrs?|met(?:re|er)s?)\b", "sqm"),
    (r"\bcommercial\s*&\s*residential\b|\bzoned commercial and residential\b|\bc ?& ?r\b", MIXED),
    (r"\bland (?:zoned )?for homes\b", "homesland"),
    (r"\b(?:b|business )([12])\s*[-/( ]\s*(?:w|white)\b\)?", r"business \1 white"), (r"\bbp[- ]+(?:w|white)\b", "business park white"),
    (r"\b(b1|b2|business [12])\s+(?:light |heavy |general )?industrial\b", r"\1"), (r"\bindustrial\s*\(?\s*(b1|b2|business [12])\b\)?", r"\1"),
    (r"\bbp (?=land\b|sites?\b|plots?\b|parcels?\b)", "business park "),
    (r"\b(?:rail|railway|train|mrt|lrt) (?=land\b|plots?\b|parcels?\b|sites?\b)", "railuse "),
    (r"\bfor my (?:own )?(?:business|school|office|company)\b|\bmy (?:office|school|shop|company) is in\b", " "),
    (r"\bhalf an? (?:km|kilomet(?:re|er))\b", "500 m"), (r"\b(?:a|one) (?:km|kilomet(?:re|er))\b", "1 km"),
    (r"\bamk\b", "ang mo kio"), (r"\bcck\b", "choa chu kang"), (r"\btpy\b", "toa payoh"),
    # "or equal to" first, before the strict words are read
    (rf"\u2265|=>|>\s*(?:or|/)?\s*=|\b{_MORE} than or equal(?: to)?|\bequal to or {_MORE[:-1]}|above|over)(?: than)?\b|\bat or (?:above|over)\b"
     r"|\b(?:above|over) or (?:at|equal(?: to)?)\b|\bnot (?:less|lower|under|below)(?: than)?\b|\bno lower than\b", " at least "),
    (rf"\u2264|=<|<\s*(?:or|/)?\s*=|\b{_LESS} than or equal(?: to)?|\bequal to or {_LESS[:-1]}|below|under)(?: than)?\b|\bat or (?:below|under)\b"
     r"|\b(?:below|under) or (?:at|equal(?: to)?)\b|\bnot (?:more|higher|over|above)(?: than)?\b|\bno higher than\b|\bnot exceeding\b", " at most "),
    (r"\b(gpr|plot ratio)(?=\d)", r"\1 "),                                                             # GPR3.0
    (NUM + r"\s*\+\s*(gpr|plot ratio)\b", r"\2 at least \1"),                                           # 3+ GPR
    (r"\b(gpr|plot ratio)\b(?:\s*(?:is|are|of|=|:))*\s*" + NUM + r"\s*(?:\+|\u2191|up\b(?: only)?)", r"\1 at least \2"),  # GPR = 2.8+
    (r"(?<!\w)(at least|at most|no less than|no more than|up to|above|over|more than|greater than|higher than|exceeding|below|under|less than|"
     r"lower than|minimum|min|[<>])\s*" + NUM + r"\s+(?:gross\s+)?(gpr|plot ratio)\b(?!\s*(?:of\s+)?\d)", r"\3 \1 \2"),  # min 3 GPR
    (r"(?<![\d.])" + NUM + r"\s+(?:gross\s+)?(gpr|plot ratio)\s+(?=(?:[a-z&]+\s+){0,3}(?:parcels?|plots?|sites?|land)\b)", r"\2 \1 "),  # 3 GPR residential plots
    (r"(?<!\w)(at least|at most|no less than|no more than|up to|above|over|more than|greater than|higher than|exceeding|below|under|"
     r"less than|lower than|minimum|min|[<>])\s+(?:an?\s+|the\s+)?(?:gross\s+)?(gpr|plot ratio)\s+(?:of\s+)?" + NUM, r"\2 \1 \3"),  # above GPR 3
    (r"(?<=[a-z\d])(?=[^\x00-\x7f])|(?<=[^\x00-\x7f])(?=[a-z\d])", " "),                                  # other scripts stand apart
]
# Questions of a kind that the data cannot answer, each with its own reason. Read before anything else.
ONE_PLAN = "only the Master Plan of 2025 is in the data, so there are no figures for other years"
KINDS = [
    (r"[\u0b80-\u0bff\u3040-\u30ff\u3400-\u9fff]", "please ask in English"),
    (r"\bwhat (?:does|do|is meant)\b.*\bmean\b|\bmeaning of\b|\bdefin(?:e|ition)\b",
     "the tool counts, adds up and lists land: what a zone allows is in the Written Statement of the Master Plan"),
    (r"(?<![\d.])(?:19[5-9]\d|20(?:[01]\d|2[0-46-9]))\b(?!\s*(?:m|km|met\w*|kilo\w*|ha|hectares?|sqm|parcels?|plots?|sites?)\b)", ONE_PLAN),
    (r"\brezoned\b|\bwhen (?:was|were|did)\b", ONE_PLAN),
    (r"^\W*(?:are|is|do|does) (?:all|every|each)\b", "a yes-or-no question about all parcels is not supported: ask how many there are, or for a list"),
    (r"\b(?:in|of|for|at) the (?:largest|biggest|smallest|most \w+) (?:planning area|subzone|town)\b", "two questions in one: ask first which place it is, then ask about that place"),
    (r"\bsingle use\b", "a parcel has one zone in the plan: ask for a land use"),
    (r"\b(?:since|over time|trends?|histor\w+|used to be|years? ago|last year|next year)\b", ONE_PLAN),
    (r"\b(?:postal )?districts?\s+\d+\b|\bd\d{1,2}\b", "postal districts are not in the data: name a planning area, a subzone or a station"),
    (r"\bgreen (?:plot ratio|gpr|mark)\b", "only the gross plot ratio of the plan is in the data"),
    (r"\bmy (?:own )?(?:business|school|office|factory|church|company|shop|mall|hotel|home|house|flat|plot|site|land)\b",
     "the tool does not know your own place: name a planning area, a subzone or a station"),
    (r"\b(?:zone|lot|phase|plot|parcel|site|(?<!planning )area)\s+\d+\b(?!\s*(?:m|km|ha|sqm)\b)", "parcels cannot be asked for by a number: name a planning area, a subzone or a station"),
    (r"\b(?:does|do|did)\b[^?.]*\bneed\b|\b(?:should|could|might)\b[^?.]*\b(?:have|get|be)\b|\bto let\b|\bfor (?:sale|lease)\b|\bbe used for\b",
     "the plan shows how land is zoned now, not what is needed, possible or on offer"),
    (r"\bhow many (?:km|m|metres|meters|kilomet\w+)\s+of\b", "lengths are not in the data: ask for the land or the number of parcels"),
    (r"\bhow (?:far|close|near)\b", "a distance cannot be asked for as such: ask for land within or beyond a distance from a station"),
    (r"\b(?:sq\.? ?f(?:ee)?t|sqft|square f(?:ee|oo)t|acres?|miles?|yards?)\b", "areas are given in hectares or square metres, and distances in metres or kilometres"),
    (r"\b(?:which|what|top \d+)\s+(?:(?:mrt|lrt|train)\s+)*stations?\b|\b(?:rank|compare)\b.*\bstations\b",
     "stations cannot be compared: name one station, or compare planning areas or subzones"),
    (r"\bs?\d{6}\b|\b(?:blk|block)\s+\d+|\bpostal\b"
     r"|(?<![\d.])(?<!top )(?<!first )\b\d+[a-z]?\s+(?!(?:largest|biggest|highest|parcels?|plots?|sites?|m|km|met\w*|kilo\w*|min\w*|ha|hectares?|sqm|"
     r"or|and|of|in|to|on|at|along|near|by|with|for|mrt|lrt)\b)(?:[a-z]+\s+){1,4}?(?:road|street|avenue|drive|crescent|lane|boulevard|close|terrace)\b"
     r"(?!\s+(?:parcels?|plots?|sites?|land|mrt|lrt|station|subzone|area))",
     "addresses are not in the data: name a planning area, a subzone or a station"),
]
PLACE_KIND = r"(?:planning areas?|subzones?|areas?|towns?|districts?)"
PLACE_ONLY = r"(?:planning areas?|subzones?|towns?|districts?)"
_OR_STATION = r"(?:planning areas?|subzones?|towns?|districts?|(?:(?:mrt|lrt|train)\s+)*stations?)"
# Questions about the places themselves; read without the names of places
ABOUT_PLACES = [r"\bhow many\s+(?:different\s+|other\s+)?" + _OR_STATION + r"\b",
                r"^\W*(?:please\s+|can you\s+)?(?:list|show|name|give)(?:\s+me)?(?:\s+(?:all|the))*\s+" + _OR_STATION + r"\b(?!.*\b(?:most|by|ranked|largest|biggest|top)\b)",
                r"\b(?:which|what)\s+" + PLACE_KIND + r"\s+(?:is|does|are|was)\b(?!\s+(?:the\s+)?(?:\d+\s+)?(?:largest|biggest)\b(?!\s+(?:parcel|plot|site)))",
                r"\bin the\s+" + PLACE_ONLY + r"\s+(?:with|that has|which has)\b", r"\bnumber of (?:different\s+)?(?:land uses?|zones?|uses)\b",
                r"\b(?:into|across|over|by|between) (?:the\s+|its\s+|different\s+)*subzones\b(?=.*\b(?:split|divided|distribut))|\b(?:split|divided|distribut\w*)\b.*\b(?:into|across|over|between) (?:the\s+|its\s+)*(?:subzones|planning areas)\b"]
AREA_UNIT = r"\s*(?:ha|hectares?|sqm|m2)\b"
# Filters the query language cannot express, or that this parser would read the wrong way
# round. Refused, so that a stated condition is never dropped or inverted without a word.
NEGATED = "negated conditions are not supported"
SHARES = "shares and averages are not supported: ask for a breakdown or a total"
UNREADABLE = [
    (r"\b(not|non|without|except\w*|excl\w*|other than|beyond|outside|isnt|arent|dont|doesnt|cant|minus|net of|apart from|(?<!set )aside|save for|instead of|rather than|(?:take|leave|taken|left|taking|leaving)\s+out)\b",
     NEGATED),
    (r"\b(?:all|every|everything|anything|any|each|land|uses?|zones?|parcels?|plots?|sites?|everywhere)\b[^.?]*\bbut\b|\bbut\s+(?:the\s+|for\s+)?" + USE + r"|\bwith\b[^.?]*\bout\b", NEGATED),
    (r"(?:!=?|=/=|<>|\u2260)\s*[a-z]|\s[-\u2212]" + USE + r"|\b(?:land|area|total|everything|all)\b[^-\u2012-\u2015\u2212~]*\s[-\u2012-\u2015\u2212~]\s*" + USE + r"[\s.?]*$", NEGATED),
    (r"\b(?:less|ex)\.?\s+(?:the\s+|all\s+)?" + USE, NEGATED),
    (r"\bhow (?:" + USE + r") (?:is|are)\b", SHARES),
    (r"\b(?:no\b(?!\.? of\b|\s+(?:more|less|further|farther) than\b)|zero\b|none\b)", NEGATED),
    (CMP_WORDS + r"\s*[\d,]*" + NUM + AREA_UNIT, "filtering by parcel size is not supported"),
    (NUM + AREA_UNIT + r"(?:\s+[a-z&]+){0,3}\s+(?:parcels?|plots?|sites?)\b|\b(?:of|are|is|about|around|exactly|roughly)\s+" + NUM + AREA_UNIT, "filtering by parcel size is not supported"),
    (NUM + AREA_UNIT + r"\s+(or|and)\s+(more|less|above|below|over|under|larger|bigger|smaller)\b", "filtering by parcel size is not supported"),
    (r"\bmax\w*\s+(?:gross\s+)?(gpr|plot ratio)\b.{0,12}\d|\b(gpr|plot ratio)\s+max\w*\b|\b(gpr|plot ratio)\b.{0,12}\d\s*max\w*\b",
     "GPR condition not understood: say 'GPR at least 3' or 'GPR at most 3'"),
    (r"\b(smallest|lowest|fewest)\b|(?<!\bat )\bleast\b", "only 'most', 'largest' and 'highest GPR' are supported"),
    (r"\b(average|median|mean|percent\w*|share|portion|proportion|fraction)\b|%",
     SHARES),
    (r"\bper (?:hectares?|sqm|km|square)\b|\bfor (?:its|their) (?:size|area)\b|\b(?:relative|compared) to (?:its|their) (?:size|area)\b",
     SHARES),
    (r"\b(?:only|just|exactly)\s+(?:1(?![\d.])|a single)\b(?!\s*(?:m|km|ha|sqm)\b)", "a number of parcels cannot be a condition"),
    (r"\b(?:how many|which|what)\s+(?:of\s+)?(?:the\s+)?\d+\s+(?:largest|biggest)\b.*\b(?:are|is|have|has)\b|\bof the \d* ?(?:largest|biggest)\b|(?:^|[.?]\s*)\s*(?:is|are|do|does)\s+the\s+(?:\d+\s+)?(?:largest|biggest)\b",
     "a question about the largest ones alone is not supported: ask for a list of them, which shows land use and plot ratio"),
    (r"\bbetween\b", "a range between two numbers or places is not supported: give one limit and one place"),
    (r"\b\d+\s*min(?:ute)?s?\b", "say '10-minute walk', or give a distance in metres"),
    (r"\bfar (away )?from (?:an?|any|the nearest|the closest|the|mrts?|lrts?|(?:mrt|lrt|train) stations?|stations?)\b",
     "please give a distance, e.g. 'more than 800 m from an MRT station'"),
]

RAIL = r"(?:mrt|lrt|station)"
DISTANCE = NUM + r"\s*(km|kilometres?|kilometers?|m|metres?|meters?)\b"
# "an MRT station", "the nearest station", "any MRT or LRT station": no station in particular
_RAIL_WORDS = r"(?:(?:mrt|lrt|train|rail|or|and)\s+)*(?:stations?|mrts?|lrts?)\b(?!\s+at\b)"
ANY_STATION = r"(?:(?:any|an|a|the|its|their|nearest|closest)\s+)*" + _RAIL_WORDS
ON_FOOT = r"(?:\s+(?:away\s+)?(?:walk(?:ing)?(?:\s+distance)?|on foot|by foot))?"
MINUTES = r"\b(?:an?\s+)?(\d+)\s*min(?:ute)?s?(?:\s+of)?\s+(?:walk(?:ing)?(?:\s+distance)?|on foot|by foot)\b"
METRES_A_MINUTE = 80
# Beyond a distance from one named station, or far from it: the circle has only an inside
AWAY = (r"(?<!\bno )(?<!\bnot )\b(?:more than|over|above|further than|farther than|greater than|at least|no less than|minimum(?: of)?|beyond|outside)\s+" + DISTANCE
        + r"|\b(?:away|far|further|farther)\s+(?:away\s+)?from\b")
INSIDE = r"(?<!\bno )\b(?:within|less than|closer than|nearer than|under|up to|at most|no more than|no further than)\s+" + DISTANCE
CLOSE_TO = r"\b(?:near|nearby|around|close to|next to|beside|surrounding|vicinity of)\s+(?:the\s+)?"
# "near a park", "300 m from a school": distances are measured from stations only
BESIDE_USE = (r"\b(?:near to|near|nearby|around|next to|beside|facing|opposite|across from|away from|surrounding|close to|adjacent to|inside|walking distance (?:of|to|from)|"
              + DISTANCE + r"\s+(?:of|from|to))\s+(?:an?\s+|the\s+|any\s+|some\s+)?" + USE + r"(?!\s+zon)")
ALSO_USE = r"\s*,?\s*(?:or|and)\s+(?:an?\s+|the\s+|any\s+)?" + USE
COMPARED = r"\b(?:more|less|fewer|greater|higher|lower|larger|bigger|smaller)\b(?:\s+[a-z\d]+){0,9}?\s+than\b"
BOTH_SIDES = r"\b(?:vs|versus|ratio|compared?|comparison|relative to|difference|each|respectively)\b|\bmore\b.*\bor\b"
ACCESS = [
    ("beyond", r"(?<!\bno )(?<!\bnot )\b(?:more than|over|further than|farther than|greater than|beyond|at least|outside(?: of)?|not within)\s+"
     + DISTANCE + ON_FOOT + r"\s+(?:away\s+)?(?:of|from|to)\s+" + ANY_STATION),
    ("within", r"\b(?:within|less than|closer than|nearer than|under|at most|up to|no more than|not more than|no further than|inside)\s+"
     + DISTANCE + ON_FOOT + r"\s+(?:away\s+)?(?:of|from|to)\s+" + ANY_STATION),
]
NEAR_ANY = (r"\b(?:(?:within\s+)?walking distance|near|close to|next to|around)\s+(?:of\s+|to\s+|from\s+)?"
            r"(?:(?:any|an|a|the nearest|the closest)\s+" + _RAIL_WORDS + r"|" + _RAIL_WORDS + r"(?=\s+in\b|\s*[?.,]*$))")
# A name of a place with one of these is the name of a road or a building: "Orchard Road", "Bishan Park"
THING = (r"(?:general hospital\b|(?:road|street|avenue|boulevard|drive|lane|crescent)\b(?!\s+(?:and\b|land|parcels?|plots?|sites?|zones?|zoning|zoned|space|use))|(?:town\s+|community\s+|general\s+)?"
         r"(?:business park|science park|industrial park|industrial estate|park|mall|plaza|church|temple|mosque|stadium|hospital|polyclinic|clinic|hotel|airport|"
         r"school|kindergarten|university|library|cemetery|golf course|market)\b(?!\s+(?:and\b|land|parcels?|plots?|sites?|zones?|zoning|zoned|space|use)))")
USE_ROAD = r"\b(?:beach|airport|university|church|temple|mosque|hospital|school|port|park|cemetery|farm|factory|market)\s+(?:road|street|avenue|boulevard|drive|lane|crescent|way|terrace|view)\b"
RANK_KIND = (r"\b" + PLACE_ONLY + r"\b|\b(?:which|what|rank|compare|top(?: \d+)?|\d+)\s+(?:of the\s+)?areas?\b|\bareas\b")
RANK = [r"\b(?:most|largest|biggest|highest|rank|ranked|ranking|compare|compared)\b", r"\btop\s+\d+\s+" + PLACE_KIND + r"\b",
        r"\b(?:which|what)\s+(?:\d+\s+)?" + PLACE_KIND + r"\s+(?:in\s+|of\s+)?(?:have|has|contain|contains)\b",
        r"\b(?:by|each|every|per)\s+" + PLACE_ONLY + r"\b"]
ISLAND = (r"\b(?:in|across|of) (?:the )?(?:whole |entire |ura )*master plan(?: 2025)?\b|\b(?:in|on|across|for|of|over|all over|throughout|around)\s+(?:the\s+)?(?:whole\s+|entire\s+)?(?:of\s+)?(?:singapore|island|country)\b"
          r"|\bisland ?wide\b|\bnation ?wide\b|\bsingapores?\b")
_LAND_USES = r"(?:land ?uses?|zonings?|zones?|(?:types?|kinds?|sorts?) of (?:land(?: ?uses?)?|zones?|zoning|uses?))\b"
# The question is about the uses, not about the parcels: "the top 3 land uses in Tampines"
ASKED_USE = (r"\b(?:which|what|how many|each|every|per|by|main|largest|biggest|most common|commonest|dominant|top|list|different)\s+"
             r"(?:(?:is|are|the|of|different|main|largest|biggest|most common|top|\d+)\s+)*" + _LAND_USES
             + r"|\bwhat(?:s| is| are)?\b.*\b(?:zoned|used|planned)\s*(?:for|as)?(?=\s*(?:$|[?,.;]|(?:around|in|near|within|at|use|say)\b))"
             + r"|\bwhat\b.*\b(?:mostly|mainly|largely|generally|primarily)\s+(?:zoned|used|planned)\b")
GPR = r"(?:gross\s+)?(?:gpr|plot ratio)s?"
GPR_CMPS = [("at least", ">="), ("no less than", ">="), ("minimum of", ">="), ("minimum", ">="), ("min of", ">="), ("min", ">="),
            ("at most", "<="), ("no more than", "<="), ("up to", "<="),
            ("above", ">"), ("over", ">"), ("more than", ">"), ("greater than", ">"), ("higher than", ">"), ("exceeding", ">"), (">", ">"),
            ("below", "<"), ("under", "<"), ("less than", "<"), ("lower than", "<"), ("<", "<"),
            ("exactly", "="), ("equal to", "="), ("equals", "="), ("of", "="), ("is", "="), ("=", "="), ("", "=")]
_WORDS_BEFORE = r"(?:\s+(?:is|are|be|of|must be|should be|that is|which is|value|value of|a|set at|zoned)\b)*?"
# the whole condition, from "GPR" to the number, and a bound that follows it ("2.5 or above", "2.8 min")
GPR_IS = (r"\b" + GPR + r"\b" + _WORDS_BEFORE + r"\s*,?\s*(" + "|".join(re.escape(w) for w, _ in GPR_CMPS if w) + r")?\s*" + NUM
          + r"(?![\d.]*\d|\s*(?:km|kilo\w*|m|met\w*|largest|biggest|highest)\b)"
          r"(?:\s*,?\s*(?:(?:and|or|and or)\s+(above|over|more|higher|greater|up|upwards|below|under|less|lower)|(at least|minimum|min|at most))\b(?!\s*(?:than\s*)?\d))?")
AFTER_GPR = r"^\s*,?\s*(?:(?:and|to|or)\s+)?(?:" + CMP_WORDS + r"\s*\d|\d|more\b|less\b)"
HAS_GPR = r"\b(?:have|has|having|with)\s+(?:an?\s+)?" + GPR + r"\b"
BY_GPR = (r"\b(?:highest|largest|biggest|greatest|top)\s+(?:(?:gross|\d+|" + USE + r")\s+)*" + GPR + r"\b"
          r"|\b(?:by|in order of|by order of|sorted by|ranked by|on)\s+(?:the\s+)?(?:highest\s+)?" + GPR + r"\b")
BY_AREA = r"\b(?:largest|biggest)\b|\b(?:by|in order of)\s+(?:the\s+)?(?:land\s+)?(?:area|size)\b"
ONE_LARGEST = r"\b(?:largest|biggest)\s+(?:single\s+)?(?:(?:" + USE + r"|and)\s+)*(?:parcel|plot|site)\b"
ORDINAL = r"\b(?:\d*(?:2nd|3rd|1st)|\d+th|second|third|fourth|fifth)\b"

# Words that carry no condition. Any other word that was not used is named in the answer, so that
# "cemetery land" can never again be answered with all the land without a word about it.
HARMLESS = set("""a about aside set brief enough taken writing actually ah all also altogether am an and any are as at be been being classed code codes contain containing contains count counted course
    courses covered dear designated do does down eh every everything find for found from get give given got ha has have having hectare hectares hello help hey hi
    how i id if ill im in include included including into is it its just kindly know lah let lets like listed located look lot lots lying m m2 make makes many marked master
    me much must my of ok okay on one or our overall parcel parcels plan planned planning please pls plot plots say see show shown site sites so some sqm tell
    thank thanks that the their them then there these they this those to total up us use used uses using want we what whats where which with w fall falls fine grateful
    reviewing study note whatever whole would you your zone zoned zones zoning land lands area areas space spaces place places subzone subzones singapore island list number
    plan sum km amount type types kind kinds 2025 meters metres meter metre across lie lies briefing broken gross within under thats""".split())
# Words about today: the plan says what land may be used for, so a note says that
TODAY = "currently now exist exists existing stand stands standing today presently".split()
# Words that a kind of answer or a condition has used
USED_BY = {
    "rank": """most largest biggest highest greatest top rank ranked ranking ranks compare compared comparison by each every per town towns district districts order single
        among lead leads first""".split(),
    "breakdown": """only mostly mainly largely generally primarily breakdown break mix composition split divided distribution by different every each most largest biggest main top common commonest dominant take takes
        up among sort sorts make""".split(),
    "area_desc": "largest biggest top by size order sorted ranked rank large big take takes single first".split(),
    "gpr_desc": "highest largest biggest greatest top by order sorted ranked rank gpr gross ratio".split(),
    "gpr": "gpr gross ratio only".split(), "total_area": "size combined only".split(), "count": ["only"], "list": "size sizes each first only".split(), "near": "near nearby around close within less than under most up only vicinity radius away mrt lrt station stations train inside surrounding beside circle".split(),
}


def tidy(question):
    text = unicodedata.normalize("NFKC", question).lower()
    for p, by in TIDY:
        text = re.sub(p, by, text)
    text = re.sub(r"\b(a|" + "|".join(NUMBER_WORDS) + r") hundred\b", lambda m: NUMBER_WORDS.get(m.group(1), "1") + "00", text)  # five hundred metres
    return re.sub(r"\b(" + "|".join(NUMBER_WORDS) + r")(?=[\s-]min)", lambda m: NUMBER_WORDS[m.group(1)], text)  # a five-minute walk


def digits(text):
    """"ten planning areas" to "10 planning areas"."""
    return re.sub(r"\b(" + "|".join(NUMBER_WORDS) + r")\b", lambda m: NUMBER_WORDS[m.group(1)], text)


def metres(m, at=1):
    return float(m.group(at)) * (1000 if m.group(at + 1).startswith("k") else 1)


def refuse(reason):
    return {"op": "refuse", "reason": reason}


def _find_name(text, candidates, after=""):
    """Longest candidate name found in text (optionally followed by `after`)."""
    best = None
    for c in candidates:
        if norm(c) in text and re.search(r"\b" + re.escape(norm(c)) + r"\b" + after, text):
            if best is None or len(c) > len(best):
                best = c
    return best


def _places_in(text, candidates):
    """All place names in the text (as norm() spells them), longest first, and the text without them."""
    found = set()
    for c in sorted({norm(c) for c in candidates}, key=len, reverse=True):
        text, n = re.subn(r"\b" + re.escape(c) + r"\b", " ", text) if c in text else (text, 0)
        if n:
            found.add(c)
    return found, text


def _station(text, sts):
    """The station meant, or None: "Bishan MRT", "the MRT at Bishan", "500 m of Bishan", "near Bishan"."""
    best = _find_name(text, sts, after=r"\s+" + RAIL)
    if best is None:
        for c in sorted(sts, key=len, reverse=True):
            if norm(c) not in text:
                continue
            name = re.escape(norm(c)) + r"\b"
            if re.search(r"\b" + RAIL + r"\s+(?:at\s+|in\s+|of\s+)?" + name, text) or re.search(CLOSE_TO + name, text) or \
                    re.search(DISTANCE + r"\s+(?:of|from|around|radius of|radius around)\s+(?:the\s+)?" + name, text):
                return c
    return best


def _apart(a, b):
    """Letters to add, drop, replace or swap to get from a to b."""
    d = {(i, 0): i for i in range(len(a) + 1)} | {(0, j): j for j in range(len(b) + 1)}
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            d[i, j] = min(d[i - 1, j] + 1, d[i, j - 1] + 1, d[i - 1, j - 1] + (a[i - 1] != b[j - 1]))
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                d[i, j] = min(d[i, j], d[i - 2, j - 2] + 1)
    return d[len(a), len(b)]


VOCABULARY = sorted({w for p, _ in PHRASES for w in p.split()} | HARMLESS | set(TODAY) | {w for v in USED_BY.values() for w in v} | set(NUMBER_WORDS)
                    | set("""within walking walk distance nearest closest more less than least most above below between without except minutes minute foot station stations plot ratio gross
                             exactly minimum maximum further farther beyond under over both hundred thousand""".split()))
NOT_A_NAME = ["upper", "lower", "north", "south", "east", "west", "central", "city", "hill", "view", "point", "bay", "road", "river", "island", "town", "bukit", "kampong", "marina", "great", "world"]
NOT_SLIPS = {"reserved", "planting", "form", "forms", "residual"}
INTRO = r"^\W*(?:im|i am|we are|were|my|this is|i work|we work|hi|hello)\b[^.?!]*[.!]\s+(?=\S)"


def spelled(n, place_words):
    """Common words with a slip of the pen put right: ("how mnay comercial sites") -> ("how many commercial sites", the slips)."""
    slips = []
    for w in dict.fromkeys(re.findall(r"[a-z]{4,}", n)):
        if w in VOCABULARY or w in place_words or w in NOT_SLIPS or w.rstrip("s") in VOCABULARY:
            continue
        near = [(_apart(w, t), t) for t in VOCABULARY if abs(len(t) - len(w)) < 3 and (
            len(w) > 6 and len(t) > 6 and _apart(w, t) <= (2 if len(t) > 9 else 1) or len(t) == len(w) and sorted(t) == sorted(w) and _apart(w, t) == 1)]
        if near:
            slips.append((w, min(near)[1]))
            n = re.sub(r"\b" + w + r"\b", min(near)[1], n)
    return n, slips


def _meant(text, candidates):
    """The place name that is one slip away from words of the text ("Queenstwon"), or None. Two slips for long names."""
    words, best = text.split(), None
    for c in sorted({norm(c) for c in candidates}):
        k = c.count(" ") + 1
        for i in range(len(words) - k + 1):
            w = " ".join(words[i:i + k])
            most = 0 if len(c) < 5 else 1 if len(c) < 8 else 2
            if abs(len(w) - len(c)) > most or all(x in HARMLESS for x in words[i:i + k]):
                continue
            far = _apart(w, c)
            if far <= most and (best is None or far < best[0]):
                best = far, c
    if best is None:  # "Ubi" is not a slip for "Kampong Ubi", but it may be what was meant
        for c in sorted({norm(c) for c in candidates}, key=lambda c: (len(c), c)):
            if " " in c and any(len(w) > 2 and w not in VOCABULARY and w not in NOT_A_NAME and w in c.split() for w in words):
                return c
    return best and best[1]


JOIN = r"\s*(?:(?:land|parcels?|plots?|sites?|zones?|areas?|uses?|spaces?|zoned)\b\s*)?(?:,|\+|\band\b|\bor\b|\bplus\b|\bas well as\b)[\s,]*(?:\band\b\s*|\bor\b\s*)?(?:(?:also|the|all|for)\b\s*)*"
TWO_CONDITIONS = "two conditions joined by 'or' are not supported: ask them one at a time"
SIDE_BY_SIDE = "two land uses stand together and it is not clear how they belong: ask for one of them, or join them with 'and'"
ONE_PLACE = "one place per question: a planning area, a subzone ('Cecil subzone') or an MRT station"
ONE_LIMIT = "GPR condition not understood: give one threshold, e.g. 'GPR above 3'"
STATIONS_ONLY = "distances are measured from MRT and LRT stations only, not from parks, schools or other land"
ONE_USE = "one question at a time: ask for each land use on its own, or for the land use mix"
NOT_PLACES = "the tool counts parcels and land, not places: ask for example which planning area has the most park land"
BUILDINGS = "roads, parks and buildings are not in the data by name: name a planning area, a subzone or a station"


USE_NO = {c: i for i, c in enumerate(dict.fromkeys(tuple(codes) for _, codes in PHRASES))}


def marked(n, places, st):
    """The question with a mark for each thing that was read: \u00a7 place, \u00a4 distance or station, \u00b6 plot ratio, \u00a5 land use."""
    for _, p in ACCESS:
        n = re.sub(p, " \u00a4 ", n)
    n = re.sub(NEAR_ANY, " \u00a4 ", n)
    for p in sorted(places, key=len, reverse=True):
        n = re.sub(r"\b" + re.escape(p) + r"\b(?:\s+(?:planning area|subzone|town|mrt|lrt|station|area)\b)*", " \u00a7 ", n)
    if st:
        n = re.sub(r"(?:\b(?:within|inside|less than|under|up to|at most|no more than|a|the)\s+)*" + DISTANCE + r"\s*(?:away\s+)?(?:radius\s+)?(?:of|from|around|to)\s+(?:the\s+)?(?:(?:mrt|lrt|station)\s+(?:at|in|of)\s+)?\u00a7", " \u00a4 ", n)
        n = re.sub(CLOSE_TO + r"(?:(?:mrt|lrt|station)\s+(?:at|in|of)\s+)?\u00a7", " \u00a4 ", n)
    n = digits(re.sub(ISLAND, " ", n))
    n = re.sub(r"\b(business |b)([12])\b", lambda m: m.group(1) + "ij"[int(m.group(2)) - 1], n)
    n = re.sub(GPR_IS, " \u00b6 ", n)
    n = re.sub(r"\b(business |b)([ij])\b", lambda m: m.group(1) + "12"["ij".index(m.group(2))], n)
    for p, codes in PHRASES:
        n = re.sub(r"\b" + re.escape(p) + r"(?:s|es)?\b", f" \u00a5{chr(0xE000 + USE_NO[tuple(codes)])} " if codes else " ? ", n)
    n = " ".join(n.split())
    same = len(set(re.findall("\u00a5(.)", n))) < 2  # "religious sites ... places of worship" are one use
    return re.sub("\u00a5.", "\u00a5" if not same else " ", n)


def joined_wrongly(t):
    """The reason why the parts of the question do not belong together in a way that a query can say, or None."""
    if re.search(r"\u00a7[\s,]*\b(?:and|or|vs|versus|plus|also)\b\s+(?:(?:the|also|in|near|around|those|within)\s+)*[\u00a7\u00a4]", t):
        return ONE_PLACE
    if re.search(r"\u00a4[\s,]*\b(?:and|or|vs|versus|plus|also)\b\s+(?:(?:the|also|near|around)\s+)*[\u00a7\u00a4]|\u00a4\s*,\s*[\u00a7\u00a4]", t):
        return ONE_PLACE  # "near Orchard and Somerset MRT"
    if re.search(r"\u00a5[^\u00a5]*\u00a4\s*,?\s*(?:and|or)?\s*(?:(?:also|an?|the|some|any|near)\s+)*\u00a5", t):
        return STATIONS_ONLY
    if re.search(r"\u00a5\s*\u00a5", t):
        return SIDE_BY_SIDE
    has = re.search(r"[\u00a4\u00b6]", t)
    for gap in re.findall(r"(?<=\u00a5)[^\u00a5]+(?=\u00a5)", t):
        plain = re.sub(r"\b(?:in|at|for|of)\s+\u00a7", " ", gap)
        if not re.fullmatch(JOIN, " ".join(plain.split()) and f" {' '.join(plain.split())} ") or plain != gap and has or re.search(r"[.?]", gap):
            return ONE_USE
    t = re.sub(r"\u00a5(?:" + JOIN + r"\u00a5)+", "\u00a5", t)
    t = re.sub(r"\b(?:parcels?|plots?|sites?|land|ha|hectares?|sqm)\s+or\s+(?:parcels?|plots?|sites?|land|ha|hectares?|sqm)\b", " ", t)
    return TWO_CONDITIONS if re.search(r"\bor\b", t) else None


def read(question):
    """(query, words that were not used, notes on how it was read)."""
    def no(why):
        return refuse(why), [], []
    raw, text = question.lower(), tidy(question)
    n = norm(text)
    for p, why in KINDS:
        if re.search(p, n):
            return no(why)
    for p in UNSAFE:
        if re.search(p, raw if p in (r";", r"--") else n):
            return no("read-only assistant: this looks like a request to change data or run code")
    n = re.sub(MINUTES, lambda m: f"{int(m.group(1)) * METRES_A_MINUTE} m walk", n)  # "a 10-minute walk" is 800 m on foot

    pas, szs, sts = names()
    every = {norm(x) for x in set(ALL_PLANNING_AREAS) | pas | szs | sts}
    m = re.match(INTRO, n)
    if m and not _places_in(m.group(0), every)[0]:  # "I'm a student working on a parks project. How much ..."
        n = n[m.end():]
    n, slips = spelled(n, {w for x in every for w in x.split()})
    whole = n
    # 1. The distance to any station
    access, said = None, ""
    for cmp, p in (*ACCESS, ("near", NEAR_ANY)):
        m = re.search(p, n)
        if m:
            said = m.group(0)
            access = {"cmp": "within", "distance_m": float(DEFAULT_RADIUS)} if cmp == "near" else {"cmp": cmp, "distance_m": metres(m)}
            if re.search(r"\b(?:walk\w*|foot)\b", said):
                access["by"] = "walk"
            if re.match(ALSO_USE, n[m.end():]):  # "within 300 m of an MRT station or a park"
                return no(STATIONS_ONLY)
            n = n[:m.start()] + " " + n[m.end():]
            break

    # 2. Places
    szs = {s for s in szs if norm(s) not in ZONING_WORDS or f"{norm(s)} subzone" in n}
    for c in every:  # "Bishan's largest park"
        if c + "s" in n and c not in ZONING_WORDS and c not in COMMON_WORDS:
            n, whole = (re.sub(r"\b" + re.escape(c) + r"s\b", c, x) for x in (n, whole))
    common = set()
    for w in COMMON_WORDS:  # "museum sites in Singapore", "garden plots in Bedok"
        if re.search(r"\b" + w + r"\b", n) and not re.search(r"\b(?:in|at|around|near|of|for|within|and)\s+(?:the\s+)?" + w + r"\b|\b" + w + r"\s+(?:subzone|planning area|mrt|lrt|station)\b", n) and (
                re.search(ISLAND, n) or _places_in(n, set(ALL_PLANNING_AREAS) | pas | szs | sts)[0] - {w}):
            pas, szs, sts = ({x for x in s if norm(x) != w} for s in (pas, szs, sts))
            common.add(w)
    # "X subzone" is taken out first: "Yishun Central subzone" also holds the name CENTRAL SUBZONE,
    # and "Tiong Bahru Station subzone" is not the station
    sz = _find_name(n, szs, after=r"\s+subzone")
    body = n.replace(norm(sz) + " subzone", " ") if sz else n
    names_all = ({a for a in ALL_PLANNING_AREAS if norm(a) not in common} | pas | szs | sts)
    places, rest = _places_in(body, names_all)
    st = _station(body, sts)
    if st and f"{norm(st)} station" in places:  # the subzone "Tiong Bahru Station" and the station Tiong Bahru
        places = places - {f"{norm(st)} station"} | {norm(st)}
    if places:  # "Punggol town", "the Bishan planning area": the label belongs to the name
        names_said = "|".join(re.escape(p) for p in sorted(places, key=len, reverse=True))
        rest = _places_in(re.sub(r"\b(" + names_said + r")\s+(?:planning area|town|district|estate|area)\b", r"\1", body), names_all)[1]
    named = digits(rest)  # the question without its place names
    if any(re.search(r"\b" + re.escape(p) + r"\s+" + THING, body) for p in places) or \
            any(not any(m in p for p in places) for m in re.findall("(" + USE_ROAD + ")", body)):
        return no(BUILDINGS)
    for p in OUT_OF_SCOPE:
        if re.search(p, rest):  # without the place names: "People's Park" does not ask about people
            return no("out of scope: only Master Plan 2025 zoning, GPR and parcel area are available")
    if re.search(HOMES, rest):
        return no("the number and place of homes are not in the Master Plan data: ask for residential land or parcels")
    signs = " ".join(re.sub(r"[\u2018\u2019'`]", "", text).split())
    for p, why in UNREADABLE:
        if re.search(p, named) or "=/=" in p and re.search(p, signs):  # norm() takes the signs out
            return no(why)
    label = "|".join(re.escape(p) for p in sorted(places, key=len, reverse=True))
    kinds = re.sub(r"\b(?:" + label + r")\s+(?:planning area|subzone|town|area|district)\b", " ", digits(body)) if label else digits(body)
    kinds = _places_in(kinds, names_all)[1]
    if any(re.search(p, kinds) for p in ABOUT_PLACES):
        return no(NOT_PLACES)
    if re.search(BESIDE_USE, named):
        return no(STATIONS_ONLY)
    q, assumed = {"access": access} if access else {}, None
    island = bool(re.search(ISLAND, rest))
    # "the Bukit Merah planning area", "Cecil subzone": a label, not a kind of place to compare
    kind = re.search(RANK_KIND, kinds)
    rank = kind.group(0) if kind and any(re.search(p, kinds) for p in RANK) else None
    uses_asked = bool(re.search(ASKED_USE, named))
    if not rank and re.search(r"\b(?:which|what)\s+(?:\d+\s+)?" + PLACE_ONLY + r"\b", kinds):
        return no(NOT_PLACES)  # "which subzones are only industrial?"
    if uses_asked and not re.search(PLACE_ONLY, kinds):
        rank = None  # "which land use has the largest area in Singapore?"
    if st and re.search(r"\b(?:walk\w*|foot)\b", rest):
        return no("a walk can be measured to the nearest station, not to a named one: ask for a distance around it, "
                  "such as 'within 800 m of Novena MRT'")
    if st and re.search(AWAY, n) and not re.search(INSIDE, n):
        return no("land beyond a distance from one station is not supported: ask for land within a distance of it, "
                  "or for land more than a distance from any station")
    if st and any(norm(s) != norm(st) and re.search(r"\b" + re.escape(norm(s)) + r"\s+" + RAIL + r"\b", body.replace(norm(st), " "))
                  for s in sts if norm(s) in places):
        return no(ONE_PLACE)
    if not st and any(re.search(CLOSE_TO + re.escape(p) + r"\b", body) for p in places):
        return no("'near' is measured from an MRT or LRT station: name one, or ask for the place itself")
    if st:
        m = re.search(DISTANCE, n)
        q["near"] = {"station": st, "radius_m": metres(m) if m else float(DEFAULT_RADIUS)}
    elif re.search(r"\b" + RAIL + r"\b", body):
        return no("no MRT or LRT station of that name is in the data" if WHOLE_ISLAND else
                  f"that MRT station is not in this extract (stations in {COVERAGE_TEXT})")
    elif re.search(r"\b(within|radius|around|walk\w*)\b", rest) and re.search(DISTANCE, rest):
        return no("a distance is measured from an MRT or LRT station: please name one")
    sz = sz or _find_name(n, {s for s in szs if s.endswith(" SUBZONE")})
    pa = _find_name(re.sub(r"\b" + re.escape(norm(st)) + r"\b", " ", n, count=1) if st else n, pas)  # Paya Lebar is a station and an area
    bare = None if st else _find_name(n, szs)
    if not sz and pa and bare and len(bare) > len(pa) and norm(pa) in norm(bare):
        sz = bare  # e.g. "Bishan East" is a subzone, not the Bishan planning area
    if pa and not sz:
        q["planning_area"] = pa
    if sz:
        q["subzone"] = sz
    elif bare and "planning_area" not in q:
        q["subzone"] = bare
    if (rank or island) and not any(k in q for k in ("near", "planning_area", "subzone")):
        q["island"] = True
    if not any(k in q for k in ("near", "planning_area", "subzone", "island")):
        other = _find_name(n, set(ALL_PLANNING_AREAS) - pas)
        if other:
            return no(f"{other} is not in this extract (only {' and '.join(COVERAGE)})")
        only = max((s for s in sts if norm(s) in places), key=len, default=None)
        if only:  # "B1 sites in Ubi"
            return no(f"{only.title()} is only the name of a station here: ask for land around it, such as 'within 400 m of {only.title()} MRT'")
        meant = _meant(rest, pas | szs | sts)
        assumed = ("please name a planning area, subzone or MRT station" + (", or add 'in Singapore' (buildings are not in the data by name)" if WHOLE_ISLAND else " in the extract")
                   + (f". Did you mean {meant.title()}?" if meant else ""))
        if not WHOLE_ISLAND or meant:
            return no(assumed)
        q["island"] = True  # if every other word is understood; see step 6
    # one place per query: a second one is refused, not dropped
    if places - {norm(x) for x in (pa, st, q.get("subzone")) if x}:
        return no(ONE_PLACE)

    why = joined_wrongly(marked(whole, places | ({norm(sz)} if sz else set()), st))
    if why:
        return no(why)

    # 3. The plot ratio
    left = re.sub(ISLAND, " ", named)
    # the digit in "business 1" is neither a GPR nor a row limit
    g = re.sub(r"\b(business |b)([12])\b", lambda m: m.group(1) + "ij"[int(m.group(2)) - 1], left)
    m = re.search(GPR_IS, g)
    if m and m.group(1) == "of" and re.search(r"\bthe\s+$", g[:m.start()]) and re.match(r"\s+(?:[a-z]+\s+){0,3}(?:parcels|plots|sites)\b", g[m.end():]):
        m = None  # "show the GPR of 10 hotel plots" asks for ten plots
    if m:
        cmp = dict(GPR_CMPS)[m.group(1) or ""]
        if m.group(3) or m.group(4):  # "2.5 or above", "2.8 min"
            if cmp != "=":
                return no(ONE_LIMIT)
            cmp = ">=" if (m.group(3) or m.group(4)) in ("above", "over", "more", "higher", "greater", "up", "upwards", "at least", "minimum", "min") else "<="
        if re.search(AFTER_GPR, g[m.end():]) or re.search(r"\bor\s+(?:with\s+|having\s+)?(?:an?\s+)?$", g[:m.start()]):
            return no(ONE_LIMIT)
        q["gpr"] = {"cmp": cmp, "value": float(m.group(2))}
        g = g[:m.start()] + " " + g[m.end():]
        left = re.sub(r"\b(business |b)([ij])\b", lambda m: m.group(1) + "12"["ij".index(m.group(2))], g)
    by_gpr = re.search(BY_GPR, g)
    asked_gpr = bool(re.search(r"\b" + GPR + r"\b", g)) and not by_gpr
    if rank and (asked_gpr or by_gpr):
        return no("places can be ranked by land or by number of parcels, not by plot ratio")
    if asked_gpr and not re.search(r"\b(?:parcels?|plots?|sites?)\b|\b" + USE, re.sub(r"\b" + GPR + r"\b", " ", g)):
        return no(assumed or ONE_LIMIT + ", or ask for the 'highest plot ratio'")  # "what is the plot ratio of Bukit Merah?"
    if asked_gpr and "gpr" not in q and re.search(HAS_GPR, g):
        return no(ONE_LIMIT)  # "plots that have a plot ratio"
    clean = re.sub(r"(?:" + CMP_WORDS + r"|\b(?:within|up to|no more than|no further than))?\s*" + DISTANCE, " ", g)
    if re.search(COMPARED, clean) or re.search(CMP_WORDS + r"\s*" + NUM, clean):
        return no("a comparison was not understood: say 'GPR above 3' or 'more than 800 m from an MRT station', and ask about one place at a time")

    # 4. Land use: longest phrases first, each span used once
    lus, spans, odd, part, rest = set(), 0, [], None, left
    for phrase, codes in PHRASES:
        rest, k = re.subn(r"\b" + re.escape(phrase) + r"(?:s|es)?\b", " ", rest)
        if k and codes:
            lus.update(codes)
            spans += 1
            if phrase in PART_OF_A_ZONE:
                part = (phrase, codes)
        elif k:
            odd.append(phrase)  # "car park" is not a land use of the plan
    if lus:
        q["land_use"] = sorted(lus)
    if spans > 1 and re.search(BOTH_SIDES, re.sub(r"\bcompared?\b", " ", rest) if rank else rest) or \
            re.search(r"\bhow (?:much|many)\b.*\bhow (?:much|many)\b", rest):
        return no(ONE_USE)
    if spans > 1 and re.search(r"\bor\b", rest) and re.search(r"\b(?:largest|biggest|larger|bigger|most|more)\b", rest):
        return no(ONE_USE)  # "which is the largest, residential or commercial land?"
    if spans > 1 and "gpr" in q and len(re.findall(r"\b(?:parcels?|plots?|sites?)\b", rest)) > 1:
        return no(ONE_USE)  # "white sites and commercial sites with GPR above 10"
    if re.search(ORDINAL, rest):
        return no("only the first ones can be shown: ask for the top 5, for example")

    if (lus != {"ROAD"} or "gpr" in q) and any(re.search(r"\b" + re.escape(p) + r"\s+(?:road|street|avenue)\b", body) for p in places):
        return no(BUILDINGS)  # "Orchard Road plots zoned hotel"

    # 5. What to do
    nums = re.sub(r"\b(?:master plan\s+)?2025\b", " ", re.sub(DISTANCE, " ", g))
    top = re.search(r"\btop\s+(\d+)\b", nums)
    many, much = re.search(r"\b(how many|number of|count|no\.? of)\b", rest), re.search(r"\b(how much|total|area of|area for|land area|land size|how big|size of|what size|sum of|sum up|amount of)\b", rest)
    units = re.search(r"\b(sqm|m2|ha|hectares?)\b", rest)
    if rank:
        if uses_asked or re.search(r"\b(mix|composition|breakdown|split)\b", rest):
            return no("one place at a time for a land use mix: name a planning area, a subzone or a station")
        if re.search(r"\b(?:less|fewer)\b", rest):
            return no("only 'most', 'largest' and 'highest GPR' are supported")
        if re.search(r"\btop\s+\d+\s+(?!" + PLACE_KIND + r")(?:[a-z&]+\s+){0,4}(?:in|per|for|of|by)\s+(?:each|every)?\s*" + PLACE_ONLY + r"\b", left) or \
                len({k.rstrip("s") for k in re.findall(r"\b" + PLACE_ONLY + r"\b", kinds)}) > 1 and re.search(r"\b(?:each|every|per)\b", rest):
            return no("a list for each place is not supported: name one planning area or subzone")
        order = re.search(r"\b(?:most|largest|biggest|highest|ranked|by|for)\b", left)
        word, after = (order.group(0), left[order.end():]) if order else ("", left)
        by = re.search(r"\bby\s+(?!" + PLACE_ONLY + r")(.*)", left)
        if by and word not in ("most",):  # "ranked by hotel land", "by number of parks"
            word, after = "by", by.group(1)
        elif word in ("by", "for", "ranked"):  # "residential land by subzone"
            after = left
        after = re.sub(r"\b" + PLACE_ONLY + r"\b", " ", after)
        sized = re.search(r"\b(land|area|space|size|ha|hectares?|sqm|zoned|zoning)\b", after)
        counted = re.search(r"\b(parcels|plots|sites|number)\b", after)
        first = re.match(r"\s*(?:the\s+|total\s+|amount of\s+|number of\s+)*(land|area|space|ha|hectares?|sqm)\b(?!\s+(?:parcels|plots|sites|uses?)\b)", after)
        if word in ("largest", "biggest") and re.match(r"\s*(?:(?:single|land|piece of)\s+)*(?:parcel|plot|site)\b", after) or re.search(r"\bin (?:one|a single|1) (?:parcel|plot|site|piece)\b", after):
            return no("the largest single parcel of each place is not supported: ask for 'the largest parcel in Singapore'")
        thing = re.match(r"\s*(?:the\s+)?(" + USE + r")", after)  # "most parks" are counted, "most greenery" is added up
        mass = bool(thing) and not thing.group(1).endswith("s") and not thing.group(1).startswith("places")
        if word in ("largest", "biggest", "highest"):
            if re.match(r"\s*(?:total\s+)?number\b", after) and not first:
                measure = "count"
            elif sized and not counted or first or not (lus or counted):
                measure = "area"  # "the largest residential area", "which planning area is the largest"
            else:  # "the largest park" is one park, not the most parks
                return no("this can mean one large parcel or much land: ask for 'the largest park in Singapore', "
                          "or which planning area has 'the most park land'")
        elif word == "most" or word == "by" and by:
            measure = "area" if first or not counted and (sized or word == "most" and mass) else "count"
        else:  # no order given: "how many parks are there in each planning area?"
            measure = "count" if many or counted and not first and not units else "area" if sized or much or units else "count"
        q |= {"op": "rank", "by": "subzone" if "subzone" in rank else "planning_area", "measure": measure}
        m = re.search(r"(?<![\d.])\b(\d+)\s+(?:of\s+(?:its|the|all)\s+)*" + PLACE_KIND + r"\b", nums) or top
        if m:
            q["limit"] = int(m.group(1))
        elif re.search(r"\bsingle (?:one|1|planning area|subzone)\b", rest):
            q["limit"] = 1
    elif uses_asked or re.search(r"\b(breakdown|break down|mix|composition|split|divided|distribution|by land use|by zoning|(?:what|which) land uses)\b|^\W*(?:the\s+|show\s+)*land ?uses?\b", rest):
        if by_gpr or not uses_asked and re.search(r"\bby\s+(?:size|area|plot|parcel|year|owner)\b", rest) and not re.search(r"\bby (?:land use|zoning|zone|use)\b", left):
            return no("a breakdown is by land use only")
        if re.search(r"\b(?:largest|biggest|top \d+)\b.*\b(?:parcels?|plots?|sites?)\b", left):
            return no("a question about the largest ones alone is not supported: ask for a list of them, which shows land use and plot ratio")
        if len(lus) == 1 and not uses_asked:
            return no("with one land use there is nothing to split: ask for its total, or which planning area has the most of it")
        q["op"] = "breakdown"
    else:
        m = top or re.search(r"(?<![\d.])\b(\d+)\s+(?:largest|biggest|highest|parcels|sites|plots|with the (?:largest|biggest|highest))\b", nums) or \
            re.search(r"\b(?:first|largest|biggest)\s+(\d+)\b", nums) or \
            re.search(r"(?<![\d.])\b(\d+)\s+(?:[a-z&]+\s+){1,3}?(?:parcels|plots|sites)\b", nums)  # "any 15 hotel plots"
        sort = "gpr_desc" if by_gpr else "area_desc" if re.search(BY_AREA, left) or top else None
        one = re.search(ONE_LARGEST, left) or re.search(r"\bwhich\s+(?:(?:" + USE + r"|single)\s+)*(?:parcel|plot|site)\b", left) or any(re.search(r"\b(?:largest|biggest)\s+(?:single\s+)?" + re.escape(p) + r"\b(?!\s+(?:parcels|plots|sites|land|area))", left)
                                                  for p, _ in PHRASES)
        listed = re.search(r"^\W*(?:please\s+)?(?:list|show|which)\b", rest) and re.search(r"\b(?:parcels|plots|sites)\b", rest) or \
            re.search(r"\b(?:each|every)\s+(?:" + USE + r"|parcel|plot|site)", left)
        if len(re.findall(r"\b(?:largest|biggest|highest)\b", left)) > 1:
            return no("one question at a time: ask for the largest or for the highest plot ratio")
        if sort and (units or much) and re.search(r"\b(?:total|sum|combined|altogether)\b", rest):
            return no("a total of the largest ones is not supported: ask for a list of them, or for the total of all")
        if sort and (one or m or not (units or much or many)) or listed and (not much or re.search(r"\b(?:each|every)\b", rest)):
            q["op"] = "list"
            if sort:
                q["sort"] = sort
            if m:
                q["limit"] = int(m.group(1))
            elif one and (units or much) or "island" in q and sort and not re.search(r"\b(parcels|plots|sites|parks|hotels|schools)\b", nums):
                q["limit"] = 1  # "how big is the largest park in Bishan?", "the largest reserve site in Singapore"
        elif units or much and not many or many and re.search(r"\btotal (?:land )?area\b", rest):
            q["op"] = "total_area"
        elif many:
            q["op"] = "count"
        else:
            q["op"] = "list"
            if m:
                q["limit"] = int(m.group(1))
    first20 = q["op"] == "list" and "island" in q and "limit" not in q and (sort or assumed)
    if first20:  # "the biggest white sites in Singapore"
        q |= {"sort": q.get("sort", "area_desc"), "limit": 20}
    try:
        q = validate(q)
    except QueryError as e:
        return no(str(e))

    # 6. What is left over
    used = {w for k in (q["op"], q.get("sort", ""), *(k for k in ("gpr", "near") if k in q), "gpr" if asked_gpr and q["op"] == "list" else "")
            for w in USED_BY.get(k, [])}
    numbers = {float(v) for v in (q.get("gpr", {}).get("value"), q.get("near", {}).get("radius_m"), q.get("limit")) if v is not None}
    rest_text = " ".join((re.sub(DISTANCE, lambda m: f"{metres(m):g} ", rest) if st else rest).split())
    if top and q["op"] == "breakdown":
        numbers.add(float(top.group(1)))
    out = [*odd]
    big = {"big"} if re.search(r"\bhow big\b", rest) else set()
    for w in dict.fromkeys(re.findall(r"\d+(?:\.\d+)?(?![^\W_])|[^\W_]+|[<>=+!~^\u2191\u2193\u2260\u00b1*]+", rest_text)):
        if w == "1" and not re.search(r"(?<![\w.])1(?![\w.])", n):  # "which one"
            continue
        if not (float(w) in numbers if re.fullmatch(r"\d+(?:\.\d+)?", w) and w != "2025" else w in HARMLESS or w in TODAY or w in used or w in big):
            out.append(w)

    if assumed and (out or not (lus or access)):  # "what is the plot ratio of Plaza Singapura?"
        return no(assumed)
    rest_text += "".join(f" {w} land" for w in odd)
    if not lus:  # "vacant land", "EC sites", "how much parking": all the land is not an answer to that
        for w in out:
            if w[0].isalpha() and re.search(r"\b" + w + r"\s+(?:land|sites?|plots?|parcels?|zones?|space)\b|\bland for " + w + r"\b|\bhow (?:much|many) " + w + r"\b", rest_text):
                return no(f"'{w}' is not a land use that the plan names: ask for example for residential, commercial, industrial, park or school land")

    # 7. What a careful reader should know
    notes = [f"Read '{a}' as '{b}'." for a, b in slips]
    if assumed:
        notes.append("No place was named, so this is about all of Singapore.")
    if first20:
        notes.append("The 20 largest are listed. For the number of all, ask 'how many'." if q["sort"] == "area_desc" else "The first 20 are listed.")
    if re.match(r"\W*(?:and\b|what about\b|how about\b|ok(?:ay)? now\b)", n):
        notes.append("Each question is read on its own: the one before is not kept.")
    if st and not re.search(r"\b" + RAIL + r"\b", body) or st and not re.search(DISTANCE, n) and not re.search(CLOSE_TO, n) and not re.search(r"\bat\b", n):
        area = any(norm(st) == norm(a) for a in pas)
        notes.append(f"Read as {q['near']['radius_m']:g} m around {st.title()} station." + (f" For the whole planning area ask 'in {st.title()}'." if area else ""))
    kinds_of_rail = {k for k in ("mrt", "lrt") if re.search(r"\b" + k + r"s?\b", said)}
    if kinds_of_rail == {"lrt"} or kinds_of_rail == {"mrt"} and (pa in LRT_TOWNS or "subzone" in q or "island" in q):
        notes.append("MRT and LRT stations are counted together.")
    if rank and re.search(r"\bdistricts?\b", kinds):
        notes.append("Read as planning areas, not as postal districts.")
    if st == "MARINA SOUTH" or access and "MARINA SOUTH" in (pa, sz):
        notes.append("Marina South station is in the data but is not open yet.")
    if part:
        notes.append(f"'{part[0]}' is not a zone of its own: this counts all land zoned {' or '.join(c.capitalize() for c in part[1])}.")
    if any(re.search(r"\b" + w + r"\b", rest) for w in TODAY):
        notes.append("This is what the plan allows, not what stands there today.")
    if spans > 1 and "gpr" in q:
        notes.append("The plot ratio limit is applied to all the land uses.")
    street = re.search(r"\b(?:on|along)\s+(?:the\s+)?" + re.escape(norm(q["subzone"])) + r"\b", body) if "subzone" in q else None
    if street:
        notes.append(f"Read as the subzone {q['subzone'].title()}, not as a street.")
    if rank and spans > 1:
        notes.append("The land uses are counted together.")
    if re.search(r"\bcommercial and residential\b", left):
        notes.append("Read as two zones. For the mixed zone write 'Commercial & Residential'.")
    return q, out, notes


def parse(question):
    return read(question)[0]


def unread(question):
    """Words and numbers of the question that did not go into the query and that may have been a condition."""
    return read(question)[1]
