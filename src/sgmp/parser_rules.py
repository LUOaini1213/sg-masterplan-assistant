"""Deterministic baseline: plain-English question -> allow-listed query dict.

No model, no network. Every rule is written down here so a planner can see why a
question was read the way it was.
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
    r"\btransactions?\b", r"\bworth\b", r"\bvalued?\b", r"\b(?:building )?heights?\b", r"\b(?:tall|taller|tallest|storeys|floors)\b|\b\d+ storey\b", r"\bpeople\b", r"\blive\b",
    r"\bhouseholds?\b", r"\bper (person|capita|resident|head|household)\b",
]
HOMES = r"\b(hdb|homes|flats|houses|apartments|condos?|condominiums?|dwellings?|(?:housing|dwelling|residential) units?)\b"
GPR_CMPS = [
    ("at least", ">="), ("no less than", ">="), (">=", ">="), ("minimum of", ">="),
    ("at most", "<="), ("no more than", "<="), ("<=", "<="), ("maximum of", "<="),
    ("up to", "<="), ("above", ">"), ("over", ">"), ("more than", ">"), ("greater than", ">"),
    ("higher than", ">"), ("exceeding", ">"), (">", ">"),
    ("below", "<"), ("under", "<"), ("less than", "<"), ("lower than", "<"), ("<", "<"),
    ("equal to", "="), ("exactly", "="), ("=", "="), ("of", "="),
]
NUM = r"(\d+(?:\.\d+)?)"
# a number after "GPR" that is really a radius or a row limit ("GPR within 800 m")
AREA_UNIT = r"\s*(?:ha|hectares?|sqm|m2|square met\w*)\b"
NOT_A_GPR = r"(?![\d.]*\d|\s*(?:km|kilo\w*|m|met\w*|largest|biggest)\b)"
CMP_WORDS = (r"(?:at least|at most|over|above|under|below|exceeding|"
             r"(?:more|less|greater|higher|lower|larger|bigger|smaller) than|[<>]=?)")
# Other spellings of the same question. Applied first, to the question in lower case.
_SIDE = (r"(at least|at most|no less than|no more than|up to|above|over|more than|greater than|higher than|exceeding|below|under|"
         r"less than|lower than|[<>]=?)")
TIDY = [
    (r"(\d),(?=\d{3}(?!\d))", r"\1"),                                                       # 1,200 m
    (r"m\u00b2", "m2"), (r"\bsquare kilomet(?:re|er)s?\b|\bsq\.? ?km\b|\bkm2\b", "hectares"),
    (r"\bhalf an? (?:km|kilomet(?:re|er))\b", "500 m"), (r"\b(?:a|one) (?:km|kilomet(?:re|er))\b", "1 km"),
    (r"\bamk\b", "ang mo kio"), (r"\bcck\b", "choa chu kang"), (r"\btpy\b", "toa payoh"),
    (NUM + r"\s*\+\s*(gpr|plot ratio)\b", r"\2 at least \1"),                                # 3+ GPR
    (r"\b(gpr|plot ratio)\s+(?:of\s+)?" + NUM + r"\s*(?:\+|(?:and|or)\s+up(?:wards?)?\b)", r"\1 at least \2"),
    (r"(?<!\w)" + _SIDE + r"\s+(?:an?\s+|the\s+)?(?:gross\s+)?(gpr|plot ratio)\s+(?:of\s+)?" + NUM, r"\2 \1 \3"),  # above GPR 3
]
# Questions of a kind that the data cannot answer, each with its own reason. Read before anything else.
ONE_PLAN = "only the Master Plan of 2025 is in the data, so there are no figures for other years"
KINDS = [
    (r"\bwhat (?:does|do|is meant)\b.*\bmean\b|\bmeaning of\b|\bdefin(?:e|ition)\b",
     "the tool counts, adds up and lists land: what a zone allows is in the Written Statement of the Master Plan"),
    (r"(?<![\d.])(?:19[5-9]\d|20(?:[01]\d|2[0-46-9]))\b(?!\s*(?:m|km|met\w*|kilo\w*|ha|hectares?|sqm|parcels?|plots?|sites?)\b)", ONE_PLAN),
    (r"\b(?:since|over time|trends?|histor\w+|used to be|years? ago|last year|next year)\b", ONE_PLAN),
    (r"\bhow (?:far|close|near)\b", "a distance cannot be asked for as such: ask for land within or beyond a distance from a station"),
    (r"\b(?:which|what|top \d+)\s+(?:(?:mrt|lrt|train)\s+)*stations?\b|\b(?:rank|compare)\b.*\bstations\b",
     "stations cannot be compared: name one station, or compare planning areas or subzones"),
    (r"\bs?\d{6}\b|\b(?:blk|block)\s+\d+|\bpostal\b"
     r"|(?<![\d.])(?<!top )(?<!first )\b\d+[a-z]?\s+(?!(?:largest|biggest|highest|parcels?|plots?|sites?|m|km|met\w*|kilo\w*|min\w*|ha|hectares?|sqm|"
     r"or|and|of|in|to|on|at|along|near|by|with|for|mrt|lrt)\b)(?:[a-z]+\s+){1,4}?(?:road|street|avenue|drive|crescent|lane|boulevard|close|terrace)\b"
     r"(?!\s+(?:parcels?|plots?|sites?|land|mrt|lrt|station|subzone|area))",
     "addresses are not in the data: name a planning area, a subzone or a station"),
]
# Filters the query language cannot express, or that this parser would read the wrong way
# round. Refused, so that a stated condition is never dropped or inverted without a word.
UNREADABLE = [
    (r"\b(not|non|without|except\w*|exclud\w*|other than|beyond|outside|isnt|arent|dont|doesnt|cant)\b|n['\u2019]t\b",
     "negated conditions are not supported"),
    (r"\b(?:no\b(?!\.? of\b|\s+(?:more|less|further|farther) than\b)|zero\b|none\b)", "negated conditions are not supported"),
    (CMP_WORDS + r"\s*[\d,]*" + NUM + AREA_UNIT, "filtering by parcel size is not supported"),
    (NUM + AREA_UNIT + r"\s+(or|and)\s+(more|less|above|below|over|under|larger|bigger|smaller)\b",
     "filtering by parcel size is not supported"),
    (r"\bmax\w* (gpr|plot ratio)\b.{0,12}\d",
     "GPR condition not understood: say 'GPR at least 3' or 'GPR at most 3'"),
    (r"\b(smallest|lowest|fewest)\b|(?<!\bat )\bleast\b", "only 'most', 'largest' and 'highest GPR' are supported"),
    (r"\b(average|median|mean|percent\w*|share|proportion|fraction)\b|%",
     "shares and averages are not supported: ask for a breakdown or a total"),
    (r"\bfar (away )?from (?:an?|any|the nearest|the closest|the|mrts?|lrts?|(?:mrt|lrt|train) stations?|stations?)\b", "please give a distance, e.g. 'more than 800 m from an MRT station'"),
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
COMPARED = r"\b(?:more|less|fewer|greater|higher|lower|larger|bigger|smaller)\b(?:\s+[a-z&]+){0,3}?\s+than\b"
ACCESS = [
    ("beyond", r"(?<!\bno )(?<!\bnot )\b(?:more than|over|further than|farther than|greater than|beyond|at least|outside(?: of)?|not within)\s+"
     + DISTANCE + ON_FOOT + r"\s+(?:away\s+)?(?:of|from|to)\s+" + ANY_STATION),
    ("within", r"\b(?:within|less than|closer than|nearer than|under|at most|up to|no more than|not more than|no further than|inside)\s+"
     + DISTANCE + ON_FOOT + r"\s+(?:of|from|to)\s+" + ANY_STATION),
]
NEAR_ANY = (r"\b(?:(?:within\s+)?walking distance|near|close to|next to|around)\s+(?:of\s+|to\s+|from\s+)?"
            r"(?:any|an|a|the nearest|the closest)\s+" + _RAIL_WORDS)
PLACE_KIND = r"(?:planning areas?|subzones?|areas?|towns?|districts?)"
# A kind of place that is not the label of a named one ("the Bukit Merah planning area") is what is compared,
# when the question also asks for an order.
RANK = [r"\b(?:most|largest|biggest|highest|rank|ranked|ranking|compare|compared)\b", r"\btop\s+\d+\s+" + PLACE_KIND + r"\b",
        r"\b(?:which|what)\s+(?:\d+\s+)?" + PLACE_KIND + r"\s+(?:have|has|contain|contains)\b",
        r"\b(?:by|each|every|per)\s+(?:planning areas?|subzones?|towns?|districts?)\b"]
ISLAND = (r"\b(?:in|on|across|for|of|over|throughout|around)\s+(?:the\s+)?(?:whole\s+|entire\s+)?(?:of\s+)?(?:singapore|island|country)\b"
          r"|\bisland ?wide\b|\bnation ?wide\b|\bsingapores?\b")
NUMBER_WORDS = {w: str(i) for i, w in enumerate(
    "one two three four five six seven eight nine ten".split(), 1)} | {"fifteen": "15", "twenty": "20", "fifty": "50"}


@lru_cache(maxsize=4096)
def norm(text):
    """One spelling for "People's Park", "Peoples Park", "One-North" and "Lakeside (Business)"."""
    text = re.sub(r"['\u2019`]", "", text.lower())
    return " ".join(re.sub(r"[-()/]", " ", text).split())


# Two subzones are called PARK and PORT. In a question about zoning these words are land uses,
# so they count as places only in "Park subzone" and "Port subzone".
ZONING_WORDS = {"park", "port"}
# Everyday words first come from vocab.py; every code can also be asked for by its own name.
PHRASES = sorted(LAND_USE_GROUPS + [(norm(c).replace("&", "and"), [c]) for c in LAND_USE_CODES
                                    if norm(c) not in {w for w, _ in LAND_USE_GROUPS}], key=lambda x: -len(x[0]))
# Words that carry no condition. Any other word that was not used is named in the answer, so that
# "cemetery land" can never again be answered with all the land without a word about it.
PLAIN = set("""a about all altogether an and any are area areas around as at available be between big biggest break breakdown
    by can code codes composition could count covered do does down each find for from give got gpr ground group has have hectare
    hectares highest how i in is it its km land largest list located lots lot m many me meters metres meter metre mix mrt lrt much
    near need number of off on or parcel parcels please plot plots ratio show site sites size sized sq sqm square split station
    stations subzone table tell than that the their there these they this to top total up us use uses using want we what whats where
    which with within would you your zone zoned zones zoning ha hello hi thanks thank under over above below least most more less
    higher lower greater exactly equal gross planning marked designated classed currently now include including altogether sum
    planning subzones town towns district districts rank compare most nearest closest any away further farther than island singapore
    wide whole entire throughout country walk train rail measured minute minutes foot lie lies lying contain contains
    combined overall only just every first types type kinds kind different every walk walking like see kindly pls say amount broken make makes take takes singapores single one divided among give inside fall falls course courses master plan place places space across whole distance radius minimum min""".split())


def tidy(question):
    text = question.lower()
    for p, by in TIDY:
        text = re.sub(p, by, text)
    return re.sub(r"\b(" + "|".join(NUMBER_WORDS) + r")(?=[\s-]min)", lambda m: NUMBER_WORDS[m.group(1)], text)  # a five-minute walk


def digits(text):
    """"ten planning areas" to "10 planning areas"."""
    return re.sub(r"\b(" + "|".join(NUMBER_WORDS) + r")\b", lambda m: NUMBER_WORDS[m.group(1)], text)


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
    """The station meant, or None: "Bishan MRT", "the MRT at Bishan", "500 m of Bishan"."""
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
            if abs(len(w) - len(c)) > most or all(x in PLAIN for x in words[i:i + k]):
                continue
            far = _apart(w, c)
            if far <= most and (best is None or far < best[0]):
                best = far, c
    return best and best[1]


def unread(question, query=None):
    """Words of the question that did not go into the query and that may have been a condition; with the query, numbers too."""
    pas, szs, sts = names()
    n = norm(tidy(question))
    n = re.sub(MINUTES, lambda m: f"{int(m.group(1)) * METRES_A_MINUTE} m walk", n)
    figures = _places_in(n, set(ALL_PLANNING_AREAS) | pas | szs | sts)[1]
    for p in (*(p for _, p in ACCESS), NEAR_ANY):
        n = re.sub(p, " ", n)
    rest = _places_in(n, set(ALL_PLANNING_AREAS) | pas | szs - {"PARK", "PORT"} | sts)[1].replace("&", "and")
    for phrase, _ in PHRASES:
        rest = re.sub(r"\b" + re.escape(phrase) + r"\w*", " ", rest)
    out = [w for w in dict.fromkeys(re.findall(r"[a-z]{3,}", rest)) if w not in PLAIN and w not in NUMBER_WORDS]
    if query:
        used = {float(v) for v in (query.get("gpr", {}).get("value"), query.get("near", {}).get("radius_m"),
                                   query.get("access", {}).get("distance_m"), query.get("limit")) if v is not None}
        figures = re.sub(DISTANCE, lambda m: f"{float(m.group(1)) * (1000 if m.group(2).startswith('k') else 1):g} ", figures)
        figures = re.sub(r"\b(?:business|b) ?[12]\b|\b2025\b", " ", figures)
        out += [f for f in dict.fromkeys(re.findall(r"(?<![\w.])\d+(?:\.\d+)?(?![\w.])", figures)) if float(f) not in used]
    return out


def parse(question):
    raw = question.lower()
    question = tidy(question)
    t = " ".join(question.replace("-", " ").split())
    for p, why in KINDS:
        if re.search(p, t):
            return refuse(why)
    for p in UNSAFE:
        if re.search(p, raw if p in (r";", r"--") else t):
            return refuse("read-only assistant: this looks like a request to change data or run code")
    access = None
    if re.search(MINUTES, norm(question)):  # "a 10-minute walk" is 800 m on foot
        t = question = re.sub(MINUTES, lambda m: f"{int(m.group(1)) * METRES_A_MINUTE} m walk", norm(question))
    for cmp, p in ACCESS:
        m = re.search(p, norm(question))
        if m:
            access = {"cmp": cmp, "distance_m": float(m.group(1)) * (1000 if m.group(2).startswith("k") else 1)}
            if re.search(r"\b(?:walk\w*|foot)\b", m.group(0)):
                access["by"] = "walk"
            question = norm(question)[:m.start()] + " " + norm(question)[m.end():]  # read; the rest is read without it
            t = question
            break
    m = None if access else re.search(NEAR_ANY, norm(question))
    if m:
        access = {"cmp": "within", "distance_m": float(DEFAULT_RADIUS)} | ({"by": "walk"} if "walking" in m.group(0) else {})
        t = question = norm(question)[:m.start()] + " " + norm(question)[m.end():]
    pas, szs, sts = names()
    n = norm(question)
    szs = {s for s in szs if norm(s) not in ZONING_WORDS or f"{norm(s)} subzone" in n}
    # "X subzone" is taken out first: "Yishun Central subzone" also holds the name CENTRAL SUBZONE,
    # and "Tiong Bahru Station subzone" is not the station
    sz = _find_name(n, szs, after=r"\s+subzone")
    body = n.replace(norm(sz) + " subzone", " ") if sz else n
    names_all = set(ALL_PLANNING_AREAS) | pas | szs | sts
    places, rest = _places_in(body, names_all)
    named = rest  # the question without its place names
    rest = rest.replace("&", "and")
    for p in OUT_OF_SCOPE:
        if re.search(p, rest):  # without the place names: "People's Park" does not ask about people
            return refuse("out of scope: only Master Plan 2025 zoning, GPR and parcel area are available")
    if re.search(HOMES, rest):
        return refuse("the number and place of homes are not in the Master Plan data: ask for residential land or parcels")
    for p, why in UNREADABLE:
        if re.search(p, t):
            return refuse(why)
    t = n
    q = {"access": access} if access else {}
    island = bool(re.search(ISLAND, rest))
    # "the Bukit Merah planning area", "Cecil subzone": a label, not a kind of place to compare
    label = "|".join(re.escape(p) for p in sorted(places, key=len, reverse=True))
    kinds = re.sub(r"\b(?:" + label + r")\s+(?:planning area|subzone|town|area|district)\b", " ", digits(body)) if label else digits(body)
    kind = re.search(r"\b" + PLACE_KIND + r"\b", _places_in(kinds, names_all)[1])
    rank = kind.group(0) if kind and any(re.search(p, kinds) for p in RANK) else None
    st = _station(body, sts)
    if st and re.search(r"\b(?:walk\w*|foot)\b", rest):
        return refuse("a walk can be measured to the nearest station, not to a named one: ask for a distance around it, "
                      "such as 'within 800 m of Novena MRT'")
    if st and re.search(AWAY, t) and not re.search(INSIDE, t):
        return refuse("land beyond a distance from one station is not supported: ask for land within a distance of it, "
                      "or for land more than a distance from any station")
    if not st and any(re.search(CLOSE_TO + re.escape(p) + r"\b", body) for p in places):
        return refuse("'near' is measured from an MRT or LRT station: name one, or ask for the place itself")
    if st:
        m = re.search(DISTANCE, t)
        radius = DEFAULT_RADIUS
        if m:
            radius = float(m.group(1)) * (1000 if m.group(2).startswith("k") else 1)
        q["near"] = {"station": st, "radius_m": radius}
    elif re.search(r"\b" + RAIL + r"\b", body):
        return refuse("no MRT or LRT station of that name is in the data" if WHOLE_ISLAND else
                      f"that MRT station is not in this extract (stations in {COVERAGE_TEXT})")
    elif re.search(r"\b(within|radius|around|walk\w*)\b", rest) and re.search(DISTANCE, rest):
        return refuse("a distance is measured from an MRT or LRT station: please name one")
    sz = sz or _find_name(t, {s for s in szs if s.endswith(" SUBZONE")})
    pa = _find_name(re.sub(r"\b" + re.escape(norm(st)) + r"\b", " ", t, count=1) if st else t, pas)  # Paya Lebar is a station and an area
    bare = None if st else _find_name(t, szs)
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
        other = _find_name(t, set(ALL_PLANNING_AREAS) - pas)
        if other:
            return refuse(f"{other} is not in this extract (only {' and '.join(COVERAGE)})")
        meant = _meant(named, pas | szs | sts)
        return refuse("please name a planning area, subzone or MRT station" + ("" if WHOLE_ISLAND else " in the extract")
                      + (f". Did you mean {meant.title()}?" if meant else ""))
    # one place per query: a second one is refused, not dropped
    if places - {norm(x) for x in (pa, st, q.get("subzone")) if x}:
        return refuse("one place per question: a planning area, a subzone ('Cecil subzone') or an MRT station")
    # land use: longest phrases first, each span consumed once; place names are already out
    # ("Prince Edward Road MRT" is not the ROAD code)
    rest = re.sub(ISLAND, " ", re.sub(r"\b" + PLACE_KIND + r"\b", " area ", rest) if rank else rest)
    lus = set()
    for phrase, codes in PHRASES:
        if re.search(r"\b" + re.escape(phrase), rest):
            lus.update(codes)
            rest = re.sub(r"\b" + re.escape(phrase) + r"\w*", " ", rest)
    if lus:
        q["land_use"] = sorted(lus)
    # GPR threshold. The digit in "business 1" or "top 5" is neither a GPR nor a row limit
    # (place names are out here too: "Pasir Panjang 1")
    nums = re.sub(r"\b(business|b) ?[12]\b", "business", named)
    nums = digits(nums)
    g = re.sub(r"\btop \d+\b", " ", nums)
    g = re.sub(r"\bmin(?:imum)?\s+(gpr|plot ratio)\s+(?:of\s+)?" + NUM, r"\1 >= \2", g)
    g = re.sub(NUM + r"\s+(?:and|or)\s+(?:above|over|more|higher|greater)\b(?!\s*(?:than\s*)?\d)", r">= \1", g)
    g = re.sub(NUM + r"\s+(?:and|or)\s+(?:below|under|less|lower)\b(?!\s*(?:than\s*)?\d)", r"<= \1", g)
    m = re.search(r"\b(gpr|plot ratio)\b(.{0,40}?)" + NUM + NOT_A_GPR, g)
    if m:
        seg = m.group(2)
        if not seg.strip():
            q["gpr"] = {"cmp": "=", "value": float(m.group(3))}
        for phrase, cmp in GPR_CMPS if seg.strip() else ():
            if phrase in seg:
                q["gpr"] = {"cmp": cmp, "value": float(m.group(3))}
                break
        if "gpr" not in q or re.match(r"\s*(and|to|or)\s+(" + CMP_WORDS + r"|\d|more\b|less\b)",
                                      g[m.end():]) or \
                re.search(r"\b" + CMP_WORDS + r"\s*" + NUM + NOT_A_GPR, g[m.end():]):
            return refuse("GPR condition not understood: give one threshold, e.g. 'GPR above 3'")
    elif re.search(NUM + r"\s+(gpr|plot ratio)\b", g):
        return refuse("GPR condition not understood: give one threshold, e.g. 'GPR above 3'")
    left = g[:m.start()] + " " + g[m.end():] if m else g  # what is left must hold no comparison
    left = re.sub(r"(?:" + CMP_WORDS + r"|\b(?:within|up to|no more than|no further than))?\s*" + DISTANCE, " ", left)
    if re.search(COMPARED, left) or re.search(CMP_WORDS + r"\s*" + NUM, left):
        return refuse("a comparison was not understood: say 'GPR above 3' or 'more than 800 m from an MRT station', and ask about one place at a time")
    # operation
    if rank and "gpr" not in q and re.search(r"\b(gpr|plot ratio)\b", named):
        return refuse("places can be ranked by land or by number of parcels, not by plot ratio")
    if rank and re.search(r"\b(mix|composition)\b", named):
        return refuse("one place at a time for a land use mix: name a planning area, a subzone or a station")
    if rank and re.search(r"\b(?:highest|by|on)\s+(?:the\s+)?(?:highest\s+)?(gpr|plot ratio)", named):
        return refuse("places can be ranked by land or by number of parcels, not by plot ratio")
    if rank:
        q |= {"op": "rank", "by": "subzone" if "subzone" in rank else "planning_area"}
        # "most park land", "largest area of", "most green space": how much; "most parks", "most hotel sites": how many
        order = re.search(r"\b(?:most|largest|biggest|highest|ranked|by|for)\b", named)
        after = named[order.end():] if order else named
        if order and order.group(0) in ("by", "for"):  # "residential land by subzone"
            after = re.sub(r"\b" + PLACE_KIND + r"\b", " ", named)
        sized = re.search(r"\b(land|area|space|size|ha|hectares?|sqm|zoned|zoning)\b", after)
        counted = re.search(r"\b(parcels|plots|sites|number)\b", named)
        if order and order.group(0) in ("largest", "biggest", "highest") and "number" not in named and (counted or not sized):
            if lus or counted:  # "the largest park" is one park, not the most parks
                return refuse("this can mean one large parcel or much land: ask for 'the largest park in Singapore', "
                              "or which planning area has 'the most park land'")
            q["measure"] = "area"  # "which planning area is the largest"
        else:
            q["measure"] = "count" if counted or not sized else "area"
        m = re.search(r"(?<![\d.])\b(\d+)\s+(?:of\s+(?:its|the|all)\s+)*" + PLACE_KIND + r"\b", nums)
        m = m or re.search(r"\btop\s+(\d+)\b", nums)
        if m:
            q["limit"] = int(m.group(1))
        elif re.search(r"\bsingle (?:one|planning area|subzone)\b", named):
            q["limit"] = 1
        try:
            return validate(q)
        except QueryError as e:
            return refuse(str(e))
    units = r"\b(sqm|m2|square met\w*|ha|hectares?)\b"
    if re.search(r"\b(breakdown|mix|composition|split|divided|distribution|by land use|by zoning|(?:what|which) land uses)\b", t):
        q["op"] = "breakdown"
    elif re.search(units, t):
        q["op"] = "total_area"
    elif re.search(r"\b(how many|number of|count|no\.? of)\b", t):
        q["op"] = "count"
    elif re.search(r"\b(how much|total|area of|land area|how big)\b", t):
        q["op"] = "total_area"
    else:
        q["op"] = "list"
        if re.search(r"\b(largest|biggest)\b", t):
            q["sort"] = "area_desc"
        elif re.search(r"\bhighest (gpr|plot ratio)|\btop\b.*\bby (gpr|plot ratio)\b", t):
            q["sort"] = "gpr_desc"
        # the figures of a distance or a plot ratio are not a number of rows
        free = re.sub(DISTANCE, " ", re.sub(r"\b(?:gpr|plot ratio)\b(?:(?!\btop\b).){0,40}?" + NUM, " ", nums) if "gpr" in q else nums)
        m = re.search(r"(?<![\d.])\b(?:top\s+)?(\d+)\s+(?:largest|biggest|highest|parcels|sites|plots|with the (?:largest|biggest|highest))\b", free) or \
            re.search(r"\b(?:top|first|largest|biggest)\s+(\d+)\b", free)
        if not m:  # "any 15 hotel plots"
            m = re.search(r"(?<![\d.])\b(\d+)\s+(?:[a-z&]+\s+){1,3}?(?:parcels|plots|sites)\b", free)
        if not m and "island" in q and "sort" in q and not re.search(r"\b(parcels|plots|sites|parks|hotels|schools)\b", nums):
            q["limit"] = 1  # "the largest reserve site in Singapore"
        if m:
            q["limit"] = int(m.group(1))
    try:
        return validate(q)
    except QueryError as e:
        return refuse(str(e))
