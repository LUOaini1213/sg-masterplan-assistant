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
    r"\btransactions?\b", r"\bbuilding heights?\b", r"\bpeople\b", r"\blive\b",
    r"\bhouseholds?\b",
]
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
# Filters the query language cannot express, or that this parser would read the wrong way
# round. Refused, so that a stated condition is never dropped or inverted without a word.
UNREADABLE = [
    (r"\b(not|non|without|except\w*|exclud\w*|other than|beyond|outside)\b|n['\u2019]t\b",
     "negated conditions are not supported"),
    (r"\bno (?!less than\b|more than\b)(\w+ than|above|below|over|under)\b",
     "negated conditions are not supported"),
    (CMP_WORDS + r"\s*[\d,]*" + NUM + AREA_UNIT, "filtering by parcel size is not supported"),
    (NUM + AREA_UNIT + r"\s+(or|and)\s+(more|less|above|below|over|under|larger|bigger|smaller)\b",
     "filtering by parcel size is not supported"),
    (r"\bmax\w* (gpr|plot ratio)\b.{0,12}\d",
     "GPR condition not understood: say 'GPR at least 3' or 'GPR at most 3'"),
    (r"\b(smallest|lowest)\b", "only 'largest' and 'highest GPR' sorting is supported"),
]


RAIL = r"(?:mrt|lrt|station)"
DISTANCE = NUM + r"\s*(km|kilometres?|kilometers?|m|metres?|meters?)\b"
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
    combined overall only just every first types type kinds kind different every walk walking place places space across whole distance radius minimum min""".split())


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
            if re.search(r"\b" + RAIL + r"\s+(?:at\s+|in\s+|of\s+)?" + name, text) or \
                    re.search(DISTANCE + r"\s+(?:of|from|around|radius of|radius around)\s+(?:the\s+)?" + name, text):
                return c
    return best


def unread(question):
    """Words of the question that did not go into the query and that may have been a condition."""
    pas, szs, sts = names()
    n = norm(question)
    rest = _places_in(n, set(ALL_PLANNING_AREAS) | pas | szs - {"PARK", "PORT"} | sts)[1].replace("&", "and")
    for phrase, _ in PHRASES:
        rest = re.sub(r"\b" + re.escape(phrase) + r"\w*", " ", rest)
    return [w for w in dict.fromkeys(re.findall(r"[a-z]{3,}", rest)) if w not in PLAIN and w not in NUMBER_WORDS]


def parse(question):
    t = " ".join(question.lower().replace("-", " ").split())
    raw = question.lower()
    for p in UNSAFE:
        if re.search(p, raw if p in (r";", r"--") else t):
            return refuse("read-only assistant: this looks like a request to change data or run code")
    pas, szs, sts = names()
    n = norm(question)
    szs = {s for s in szs if norm(s) not in ZONING_WORDS or f"{norm(s)} subzone" in n}
    # "X subzone" is taken out first: "Yishun Central subzone" also holds the name CENTRAL SUBZONE,
    # and "Tiong Bahru Station subzone" is not the station
    sz = _find_name(n, szs, after=r"\s+subzone")
    body = n.replace(norm(sz) + " subzone", " ") if sz else n
    places, rest = _places_in(body, set(ALL_PLANNING_AREAS) | pas | szs | sts)
    named = rest  # the question without its place names
    rest = rest.replace("&", "and")
    for p in OUT_OF_SCOPE:
        if re.search(p, rest):  # without the place names: "People's Park" does not ask about people
            return refuse("out of scope: only Master Plan 2025 zoning, GPR and parcel area are available")
    for p, why in UNREADABLE:
        if re.search(p, t):
            return refuse(why)
    t = n
    q = {}
    st = _station(body, sts)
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
    pa = _find_name(t, pas)
    bare = None if st else _find_name(t, szs)
    if not sz and pa and bare and len(bare) > len(pa) and norm(pa) in norm(bare):
        sz = bare  # e.g. "Bishan East" is a subzone, not the Bishan planning area
    if pa and not sz and not (st and norm(pa) in norm(st)):
        q["planning_area"] = pa
    if sz:
        q["subzone"] = sz
    elif bare and "planning_area" not in q:
        q["subzone"] = bare
    if not any(k in q for k in ("near", "planning_area", "subzone")):
        other = _find_name(t, set(ALL_PLANNING_AREAS) - pas)
        if other:
            return refuse(f"{other} is not in this extract (only {' and '.join(COVERAGE)})")
        return refuse("please name a planning area, subzone or MRT station" + ("" if WHOLE_ISLAND else " in the extract"))
    # one place per query: a second one is refused, not dropped
    if places - {norm(x) for x in (pa, st, q.get("subzone")) if x}:
        return refuse("one place per question: a planning area, a subzone ('Cecil subzone') or an MRT station")
    # land use: longest phrases first, each span consumed once; place names are already out
    # ("Prince Edward Road MRT" is not the ROAD code)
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
    nums = re.sub(r"\b(" + "|".join(NUMBER_WORDS) + r")\b", lambda m: NUMBER_WORDS[m.group(1)], nums)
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
    # operation
    units = r"\b(sqm|m2|square met\w*|ha|hectares?)\b"
    if re.search(r"\b(breakdown|mix|composition|split|by land use|by zoning)\b", t):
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
        m = re.search(r"\b(?:top\s+)?(\d+)\s+(?:largest|biggest|highest|parcels|sites|plots)\b", nums) or \
            re.search(r"\b(?:top|first|largest|biggest)\s+(\d+)\b", nums)
        if m:
            q["limit"] = int(m.group(1))
    try:
        return validate(q)
    except QueryError as e:
        return refuse(str(e))
