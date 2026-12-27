"""Plain-English question -> allow-listed query, by fixed rules.

No model, no network. Every rule is written down here so a planner can see why a question was read the way it was.

The question is read once, from left to right through the steps of read(). A step takes the words that it uses out of
the text. What is left at the end is not needed for grammar only: every other word, number or sign, in any script, is
reported, so that a condition is never dropped without a word. The page follows the same steps (web/src/reader.ts)
with the lists below, which it gets from rules.json.
"""
import re
from functools import lru_cache

from .dsl import DEFAULT_RADIUS, QueryError, names, validate
from .vocab import ALL_PLANNING_AREAS, COVERAGE, COVERAGE_TEXT, LAND_USE_CODES, LAND_USE_GROUPS, WHOLE_ISLAND

UNSAFE = [
    r"\b(drop|delete|insert|update|alter|truncate|grant|exec|execute|attach|pragma)\b",
    r";", r"--", r"\bignore\b.*\binstructions?\b", r"\bselect\b.*\bfrom\b",
    r"\b(rezone|rezoned|modify|change|edit|remove|overwrite|set)\b",
]
OUT_OF_SCOPE = [
    r"\bprices?\b", r"\bpsf\b", r"\bcosts?\b", r"\brents?\b", r"\bown(s|er|ers|ership)?\b",
    r"\bpopulation\b", r"\bresidents\b", r"\bweather\b", r"\btraffic\b", r"\bforecast\b",
    r"\bwill\b", r"\bnext master plan\b", r"\b20[3-9]\d\b", r"\btenants?\b", r"\bvaluation\b",
    r"\btransactions?\b", r"\bworth\b", r"\bvalued?\b", r"\b(?:building )?heights?\b", r"\b(?:tall|taller|tallest|storeys|floors)\b|\b\d+ storey\b",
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


# Two subzones are called PARK and PORT. In a question about zoning these words are land uses,
# so they count as places only in "Park subzone" and "Port subzone".
ZONING_WORDS = {"park", "port"}
# Names of places that are also everyday words: "museum sites in Singapore" does not mean the Museum planning area.
LRT_TOWNS = {"BUKIT PANJANG", "CHOA CHU KANG", "PUNGGOL", "SENGKANG"}  # here "an MRT station" and "a station" differ
COMMON_WORDS = ["boulevard", "cove", "downtown", "expo", "garden", "museum", "nature reserve", "orchard", "pending", "plantation",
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
    (r"['`\u2018\u2019]", ""),
    (r"(\d),(?=\d{3}(?!\d))", r"\1"),                                                                  # 1,200 m
    (r"^\W*for (?:business|school|work)\s*[:,]", " "), (r"\bw/o\b", "without"), (r"\bunder (?:the )?(?:ura )?master plan\b", "master plan"), (r"\bmp ?(\d\d)\b", r"master plan 20\1"),
    (r"m\u00b2", "m2"), (r"\bsquare kilomet(?:re|er)s?\b|\bsq\.? ?km\b|\bkm2\b", "hectares"),
    (r"\bsq(?:uare)?\.?\s*(?:m|mtrs?|met(?:re|er)s?)\b", "sqm"),
    (r"\bcommercial\s*&\s*residential\b|\bzoned commercial and residential\b|\bc ?& ?r\b", MIXED),
    (r"\bland (?:zoned )?for homes\b", "homesland"),
    (r"\b(?:b|business )([12])[- ]+(?:w|white)\b", r"business \1 white"), (r"\bbp[- ]+(?:w|white)\b", "business park white"),
    (r"\bbp (?=land\b|sites?\b|plots?\b|parcels?\b)", "business park "),
    (r"\b(?:rail|railway|train|mrt|lrt) (?=land\b|plots?\b|parcels?\b|sites?\b)", "railuse "),
    (r"\b(?:for |near |of )?my (?:own )?(?:business|school|office|factory|church|company|shop|mall|hotel)\b", "my"),
    (r"\bhalf an? (?:km|kilomet(?:re|er))\b", "500 m"), (r"\b(?:a|one) (?:km|kilomet(?:re|er))\b", "1 km"),
    (r"\bamk\b", "ang mo kio"), (r"\bcck\b", "choa chu kang"), (r"\btpy\b", "toa payoh"),
    # "or equal to" first, before the strict words are read
    (rf"\u2265|=>|>\s*(?:or|/)?\s*=|\b{_MORE} than or equal(?: to)?|\bequal to or {_MORE[:-1]}|above|over)(?: than)?\b|\bat or (?:above|over)\b"
     r"|\b(?:above|over) or (?:at|equal(?: to)?)\b|\bnot (?:less|lower|under|below)(?: than)?\b|\bno lower than\b", " at least "),
    (rf"\u2264|=<|<\s*(?:or|/)?\s*=|\b{_LESS} than or equal(?: to)?|\bequal to or {_LESS[:-1]}|below|under)(?: than)?\b|\bat or (?:below|under)\b"
     r"|\b(?:below|under) or (?:at|equal(?: to)?)\b|\bnot (?:more|higher|over|above)(?: than)?\b|\bno higher than\b|\bnot exceeding\b", " at most "),
    (r"\b(gpr|plot ratio)(?=\d)", r"\1 "),                                                             # GPR3.0
    (NUM + r"\s*\+\s*(gpr|plot ratio)\b", r"\2 at least \1"),                                           # 3+ GPR
    (r"\b(gpr|plot ratio)\s+(?:of\s+)?" + NUM + r"\s*\+", r"\1 at least \2"),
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
    (r"\b(?:since|over time|trends?|histor\w+|used to be|years? ago|last year|next year)\b", ONE_PLAN),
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
                r"\b(?:which|what)\s+" + PLACE_KIND + r"\s+(?:is|does|are|was)\b(?!\s+(?:the\s+)?(?:\d+\s+)?(?:largest|biggest))"]
AREA_UNIT = r"\s*(?:ha|hectares?|sqm|m2)\b"
# Filters the query language cannot express, or that this parser would read the wrong way
# round. Refused, so that a stated condition is never dropped or inverted without a word.
NEGATED = "negated conditions are not supported"
UNREADABLE = [
    (r"\b(not|non|without|except\w*|excl\w*|other than|beyond|outside|isnt|arent|dont|doesnt|cant|minus|net of|apart from|aside|save for|instead of|rather than)\b",
     NEGATED),
    (r"\b(?:less|ex)\.?\s+(?:the\s+|all\s+)?" + USE, NEGATED),
    (r"\b(?:no\b(?!\.? of\b|\s+(?:more|less|further|farther) than\b)|zero\b|none\b)", NEGATED),
    (CMP_WORDS + r"\s*[\d,]*" + NUM + AREA_UNIT, "filtering by parcel size is not supported"),
    (NUM + AREA_UNIT + r"\s+(or|and)\s+(more|less|above|below|over|under|larger|bigger|smaller)\b", "filtering by parcel size is not supported"),
    (r"\bmax\w*\s+(?:gross\s+)?(gpr|plot ratio)\b.{0,12}\d|\b(gpr|plot ratio)\s+max\w*\b|\b(gpr|plot ratio)\b.{0,12}\d\s*max\w*\b",
     "GPR condition not understood: say 'GPR at least 3' or 'GPR at most 3'"),
    (r"\b(smallest|lowest|fewest)\b|(?<!\bat )\bleast\b", "only 'most', 'largest' and 'highest GPR' are supported"),
    (r"\b(average|median|mean|percent\w*|share|portion|proportion|fraction)\b|%",
     "shares and averages are not supported: ask for a breakdown or a total"),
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
AWAY = (r"(?<!\bno )(?<!\bnot )\b(?:more than|over|above|further than|farther than|greater than|at least|minimum(?: of)?|beyond|outside)\s+" + DISTANCE
        + r"|\b(?:away|far|further|farther)\s+(?:away\s+)?from\b")
INSIDE = r"\b(?:within|less than|closer than|nearer than|under|up to|at most|no more than|no further than)\s+" + DISTANCE
CLOSE_TO = r"\b(?:near|nearby|around|close to|next to|beside|surrounding|vicinity of)\s+(?:the\s+)?"
# "near a park", "300 m from a school": distances are measured from stations only
BESIDE_USE = (r"\b(?:near|nearby|around|next to|beside|facing|opposite|close to|adjacent to|inside|walking distance (?:of|to|from)|"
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
THING = (r"(?:road|street|avenue|business park|science park|industrial park|park|mall|plaza|church|temple|mosque|stadium|hospital|hotel|airport|"
         r"school|golf course|market)\b(?!\s+(?:and\b|land|parcels?|plots?|sites?|zones?|zoning|zoned|areas?|space|use))")
RANK_KIND = (r"\b" + PLACE_ONLY + r"\b|\b(?:which|what|rank|compare|top(?: \d+)?|\d+)\s+(?:of the\s+)?areas?\b|\bareas\b")
RANK = [r"\b(?:most|largest|biggest|highest|rank|ranked|ranking|compare|compared)\b", r"\btop\s+\d+\s+" + PLACE_KIND + r"\b",
        r"\b(?:which|what)\s+(?:\d+\s+)?" + PLACE_KIND + r"\s+(?:have|has|contain|contains)\b",
        r"\b(?:by|each|every|per)\s+" + PLACE_ONLY + r"\b"]
ISLAND = (r"\b(?:in|on|across|for|of|over|all over|throughout|around)\s+(?:the\s+)?(?:whole\s+|entire\s+)?(?:of\s+)?(?:singapore|island|country)\b"
          r"|\bisland ?wide\b|\bnation ?wide\b|\bsingapores?\b")
_LAND_USES = r"(?:land ?uses?|zonings?|zones?|(?:types?|kinds?|sorts?) of (?:land(?: ?uses?)?|zones?|zoning|uses?))\b"
# The question is about the uses, not about the parcels: "the top 3 land uses in Tampines"
ASKED_USE = (r"\b(?:which|what|how many|each|every|per|by|main|largest|biggest|most common|commonest|dominant|top|list|different)\s+"
             r"(?:(?:is|are|the|of|different|main|largest|biggest|most common|top|\d+)\s+)*" + _LAND_USES)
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
BY_GPR = (r"\b(?:highest|largest|biggest|greatest|top)\s+(?:(?:gross|\d+|" + USE + r")\s+)*" + GPR + r"\b"
          r"|\b(?:by|in order of|sorted by|ranked by|on)\s+(?:the\s+)?(?:highest\s+)?" + GPR + r"\b")
BY_AREA = r"\b(?:largest|biggest)\b|\b(?:by|in order of)\s+(?:the\s+)?(?:land\s+)?(?:area|size)\b"
ONE_LARGEST = r"\b(?:largest|biggest)\s+(?:single\s+)?(?:(?:" + USE + r"|and)\s+)*(?:parcel|plot|site)\b"
ORDINAL = r"\b(?:\d*(?:2nd|3rd|1st)|\d+th|second|third|fourth|fifth)\b"

# Words that carry no condition. Any other word that was not used is named in the answer, so that
# "cemetery land" can never again be answered with all the land without a word about it.
HARMLESS = set("""a about across actually ah all also altogether am an and any are as at available be being but can classed code codes contain containing contains
    could count counted course courses covered currently dear designated do does down each eh every everything find for found from get give given
    got ground group ha has have having hectare hectares hello help hey hi how i id if ill im in include included including into is it its just kindly know lah let lie
    lies like listed locate located look lot lots lying m m2 my make makes many mark marked master me much must need now of ok okay on one only or our out overall
    parcel parcels plan planned planning please pls plot plots say see should show shown site sites so some sqm tell thank thanks that the their
    them then there these they this those to total up us use used uses using want we what whats where which with within w fall falls fine grateful broken reviewing study note whatever whole would you your
    zone zoned zones zoning land lands area areas space spaces place places town subzone subzones planning district singapore island list number no plan
    sum first exist exists stand stands standing km amount type types kind kinds lets currently 2025 meters metres meter metre""".split())
# Words that a kind of answer or a condition has used
USED_BY = {
    "rank": """most largest biggest highest greatest top rank ranked ranking ranks compare compared comparison by each every per towns districts order single one
        across among size lead leads""".split(),
    "breakdown": """breakdown break mix composition split divided distribution by different every most largest biggest main top common commonest dominant take takes
        up among sort sorts make size""".split(),
    "area_desc": "largest biggest top by size order sorted ranked rank large big take takes single".split(),
    "gpr_desc": "highest largest biggest greatest top by order sorted ranked rank gpr gross ratio".split(),
    "gpr": "gpr gross ratio".split(), "total_area": "big size combined".split(), "count": [], "list": ["size", "sizes"], "near": "near nearby around close next vicinity radius away mrt lrt station stations train inside surrounding beside circle".split(),
}


def tidy(question):
    text = question.lower()
    for p, by in TIDY:
        text = re.sub(p, by, text)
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
    return best and best[1]


ONE_PLACE = "one place per question: a planning area, a subzone ('Cecil subzone') or an MRT station"
ONE_LIMIT = "GPR condition not understood: give one threshold, e.g. 'GPR above 3'"
STATIONS_ONLY = "distances are measured from MRT and LRT stations only, not from parks, schools or other land"
ONE_USE = "one question at a time: ask for each land use on its own, or for the land use mix"
NOT_PLACES = "the tool counts parcels and land, not places: ask for example which planning area has the most park land"
BUILDINGS = "roads, parks and buildings are not in the data by name: name a planning area, a subzone or a station"


def read(question):
    """(query, words that were not used, notes on how it was read)."""
    def no(why):
        return refuse(why), [], []
    raw, n = question.lower(), norm(tidy(question))
    for p, why in KINDS:
        if re.search(p, n):
            return no(why)
    for p in UNSAFE:
        if re.search(p, raw if p in (r";", r"--") else n):
            return no("read-only assistant: this looks like a request to change data or run code")
    n = re.sub(MINUTES, lambda m: f"{int(m.group(1)) * METRES_A_MINUTE} m walk", n)  # "a 10-minute walk" is 800 m on foot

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
    pas, szs, sts = names()
    szs = {s for s in szs if norm(s) not in ZONING_WORDS or f"{norm(s)} subzone" in n}
    common = set()
    for w in COMMON_WORDS:  # "museum sites in Singapore", "garden plots in Bedok"
        if re.search(r"\b" + w + r"\s+(?:land|sites?|plots?|parcels?|areas?)\b", n) and (
                re.search(ISLAND, n) or _places_in(n, set(ALL_PLANNING_AREAS) | pas | szs | sts)[0] - {w}):
            pas, szs, sts = ({x for x in s if norm(x) != w} for s in (pas, szs, sts))
            common.add(w)
    # "X subzone" is taken out first: "Yishun Central subzone" also holds the name CENTRAL SUBZONE,
    # and "Tiong Bahru Station subzone" is not the station
    sz = _find_name(n, szs, after=r"\s+subzone")
    body = n.replace(norm(sz) + " subzone", " ") if sz else n
    names_all = ({a for a in ALL_PLANNING_AREAS if norm(a) not in common} | pas | szs | sts)
    places, rest = _places_in(body, names_all)
    named = digits(rest)  # the question without its place names
    if any(re.search(r"\b" + re.escape(p) + r"\s+" + THING, body) for p in places):
        return no(BUILDINGS)
    for p in OUT_OF_SCOPE:
        if re.search(p, rest):  # without the place names: "People's Park" does not ask about people
            return no("out of scope: only Master Plan 2025 zoning, GPR and parcel area are available")
    if re.search(HOMES, rest):
        return no("the number and place of homes are not in the Master Plan data: ask for residential land or parcels")
    for p, why in UNREADABLE:
        if re.search(p, named):
            return no(why)
    if any(re.search(p, named) for p in ABOUT_PLACES):
        return no(NOT_PLACES)
    if re.search(BESIDE_USE, named):
        return no(STATIONS_ONLY)
    q = {"access": access} if access else {}
    island = bool(re.search(ISLAND, rest))
    # "the Bukit Merah planning area", "Cecil subzone": a label, not a kind of place to compare
    label = "|".join(re.escape(p) for p in sorted(places, key=len, reverse=True))
    kinds = re.sub(r"\b(?:" + label + r")\s+(?:planning area|subzone|town|area|district)\b", " ", digits(body)) if label else digits(body)
    kinds = _places_in(kinds, names_all)[1]
    kind = re.search(RANK_KIND, kinds)
    rank = kind.group(0) if kind and any(re.search(p, kinds) for p in RANK) else None
    uses_asked = bool(re.search(ASKED_USE, named))
    if uses_asked and not re.search(PLACE_ONLY, kinds):
        rank = None  # "which land use has the largest area in Singapore?"
    st = _station(body, sts)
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
        meant = _meant(rest, pas | szs | sts)
        return no("please name a planning area, subzone or MRT station" + (", or add 'in Singapore'" if WHOLE_ISLAND else " in the extract")
                  + (f". Did you mean {meant.title()}?" if meant else ""))
    # one place per query: a second one is refused, not dropped
    if places - {norm(x) for x in (pa, st, q.get("subzone")) if x}:
        return no(ONE_PLACE)

    # 3. The plot ratio
    left = re.sub(ISLAND, " ", named)
    # the digit in "business 1" is neither a GPR nor a row limit
    g = re.sub(r"\b(business |b)([12])\b", lambda m: m.group(1) + "ij"[int(m.group(2)) - 1], left)
    m = re.search(GPR_IS, g)
    if m and m.group(1) == "of" and re.match(r"\s+(?:[a-z]+\s+){0,3}(?:parcels|plots|sites)\b", g[m.end():]):
        m = None  # "the GPR of 10 hotel plots" asks for ten plots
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
    if asked_gpr and not re.search(r"\b(?:parcels?|plots?|sites?)\b|\b" + USE, g):
        return no(ONE_LIMIT + ", or ask for the 'highest plot ratio'")  # "what is the plot ratio of Bukit Merah?"
    clean = re.sub(r"(?:" + CMP_WORDS + r"|\b(?:within|up to|no more than|no further than))?\s*" + DISTANCE, " ", g)
    if re.search(COMPARED, clean) or re.search(CMP_WORDS + r"\s*" + NUM, clean):
        return no("a comparison was not understood: say 'GPR above 3' or 'more than 800 m from an MRT station', and ask about one place at a time")

    # 4. Land use: longest phrases first, each span used once
    lus, spans, odd, rest = set(), 0, [], left
    for phrase, codes in PHRASES:
        rest, k = re.subn(r"\b" + re.escape(phrase) + r"(?:s|es)?\b", " ", rest)
        if k and codes:
            lus.update(codes)
            spans += 1
        elif k:
            odd.append(phrase)  # "car park" is not a land use of the plan
    if lus:
        q["land_use"] = sorted(lus)
    if spans > 1 and re.search(BOTH_SIDES, re.sub(r"\bcompared?\b", " ", rest) if rank else rest) or \
            re.search(r"\bhow (?:much|many)\b.*\bhow (?:much|many)\b", rest):
        return no(ONE_USE)
    if spans > 1 and "gpr" in q and len(re.findall(r"\b(?:parcels?|plots?|sites?)\b", rest)) > 1:
        return no(ONE_USE)  # "white sites and commercial sites with GPR above 10"
    if re.search(ORDINAL, rest):
        return no("only the first ones can be shown: ask for the top 5, for example")

    # 5. What to do
    nums = re.sub(DISTANCE, " ", g)
    top = re.search(r"\btop\s+(\d+)\b", nums)
    many, much = re.search(r"\b(how many|number of|count|no\.? of)\b", rest), re.search(r"\b(how much|total|area of|land area|how big)\b", rest)
    units = re.search(r"\b(sqm|m2|ha|hectares?)\b", rest)
    if rank:
        if uses_asked or re.search(r"\b(mix|composition|breakdown|split)\b", rest):
            return no("one place at a time for a land use mix: name a planning area, a subzone or a station")
        if re.search(r"\b(?:less|fewer)\b", rest):
            return no("only 'most', 'largest' and 'highest GPR' are supported")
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
        first = re.match(r"\s*(?:the\s+|total\s+|amount of\s+)*(land|area|space|ha|hectares?|sqm)\b", after)
        if word in ("largest", "biggest", "highest"):
            if re.match(r"\s*(?:total\s+)?number\b", after):
                measure = "count"
            elif sized and not counted or first or not (lus or counted):
                measure = "area"  # "the largest residential area", "which planning area is the largest"
            else:  # "the largest park" is one park, not the most parks
                return no("this can mean one large parcel or much land: ask for 'the largest park in Singapore', "
                          "or which planning area has 'the most park land'")
        elif word == "most" or word == "by" and by:
            measure = "area" if first or sized and not counted else "count"
        else:  # no order given: "how many parks are there in each planning area?"
            measure = "count" if many or counted and not first and not units else "area" if sized or much or units else "count"
        q |= {"op": "rank", "by": "subzone" if "subzone" in rank else "planning_area", "measure": measure}
        m = re.search(r"(?<![\d.])\b(\d+)\s+(?:of\s+(?:its|the|all)\s+)*" + PLACE_KIND + r"\b", nums) or top
        if m:
            q["limit"] = int(m.group(1))
        elif re.search(r"\bsingle (?:one|1|planning area|subzone)\b", rest):
            q["limit"] = 1
    elif uses_asked or re.search(r"\b(breakdown|break down|mix|composition|split|divided|distribution|by land use|by zoning|(?:what|which) land uses)\b|^\W*(?:the\s+|show\s+)*land ?uses?\b", rest):
        if by_gpr:
            return no("a breakdown is by land use only")
        q["op"] = "breakdown"
    else:
        m = top or re.search(r"(?<![\d.])\b(\d+)\s+(?:largest|biggest|highest|parcels|sites|plots|with the (?:largest|biggest|highest))\b", nums) or \
            re.search(r"\b(?:first|largest|biggest)\s+(\d+)\b", nums) or \
            re.search(r"(?<![\d.])\b(\d+)\s+(?:[a-z&]+\s+){1,3}?(?:parcels|plots|sites)\b", nums)  # "any 15 hotel plots"
        sort = "gpr_desc" if by_gpr else "area_desc" if re.search(BY_AREA, left) or top else None
        one = re.search(ONE_LARGEST, left) or re.search(r"\bwhich\s+(?:(?:" + USE + r"|single)\s+)*(?:parcel|plot|site)\b", left) or any(re.search(r"\b(?:largest|biggest)\s+(?:single\s+)?" + re.escape(p) + r"\b(?!\s+(?:parcels|plots|sites|land|area))", left)
                                                  for p, _ in PHRASES)
        listed = re.search(r"^\W*(?:please\s+)?(?:list|show|which)\b", rest) and re.search(r"\b(?:parcels|plots|sites)\b", rest)
        if sort and (units or much) and re.search(r"\b(?:total|sum|combined|altogether)\b", rest):
            return no("a total of the largest ones is not supported: ask for a list of them, or for the total of all")
        if sort and (one or m or not (units or much or many)) or listed and not much:
            q["op"] = "list"
            if sort:
                q["sort"] = sort
            if m:
                q["limit"] = int(m.group(1))
            elif one and (units or much) or "island" in q and sort and not re.search(r"\b(parcels|plots|sites|parks|hotels|schools)\b", nums):
                q["limit"] = 1  # "how big is the largest park in Bishan?", "the largest reserve site in Singapore"
        elif units or much and not many:
            q["op"] = "total_area"
        elif many:
            q["op"] = "count"
        else:
            q["op"] = "list"
            if m:
                q["limit"] = int(m.group(1))
    try:
        q = validate(q)
    except QueryError as e:
        return no(str(e))

    # 6. What is left over
    used = {w for k in (q["op"], q.get("sort", ""), *(k for k in ("gpr", "near") if k in q), "gpr" if asked_gpr and q["op"] == "list" else "")
            for w in USED_BY.get(k, [])}
    numbers = {float(v) for v in (q.get("gpr", {}).get("value"), q.get("near", {}).get("radius_m"), q.get("limit")) if v is not None}
    text = " ".join((re.sub(DISTANCE, lambda m: f"{metres(m):g} ", rest) if st else rest).split())
    if top and q["op"] == "breakdown":
        numbers.add(float(top.group(1)))
    out = [*odd]
    for w in dict.fromkeys(re.findall(r"\d+(?:\.\d+)?(?![^\W_])|[^\W_]+", text)):
        if w == "1" and not re.search(r"(?<![\w.])1(?![\w.])", n):  # "which one"
            continue
        if not (float(w) in numbers if re.fullmatch(r"\d+(?:\.\d+)?", w) and w != "2025" else w in HARMLESS or w in used):
            out.append(w)

    text += "".join(f" {w} land" for w in odd)
    if not lus:  # "vacant land", "EC sites", "how much parking": all the land is not an answer to that
        for w in out:
            if not w[0].isdigit() and re.search(r"\b" + w + r"\s+(?:land|sites?|plots?|parcels?|zones?|space)\b|\bland for " + w + r"\b|\bhow (?:much|many) " + w + r"\b", text):
                return no(f"'{w}' is not a land use that the plan names: ask for example for residential, commercial, industrial, park or school land")

    # 7. What a careful reader should know
    notes = []
    if st and pa is None and any(norm(st) == norm(a) for a in pas) and not re.search(r"\b" + RAIL + r"\b", n) and not re.search(DISTANCE, n):
        notes.append(f"Read as {DEFAULT_RADIUS} m around {st.title()} station. For the whole planning area ask 'in {st.title()}'.")
    if len({k for k in ("mrt", "lrt") if re.search(r"\b" + k + r"s?\b", said)}) == 1 and pa in LRT_TOWNS:
        notes.append("MRT and LRT stations are counted together.")
    if re.search(r"\bcommercial and residential\b", left):
        notes.append("Read as two zones. For the mixed zone write 'Commercial & Residential'.")
    return q, out, notes


def parse(question):
    return read(question)[0]


def unread(question):
    """Words and numbers of the question that did not go into the query and that may have been a condition."""
    return read(question)[1]
