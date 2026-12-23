"""Deterministic baseline: plain-English question -> allow-listed query dict.

No model, no network. Every rule is written down here so a planner can see why a
question was read the way it was.
"""
import re

from .dsl import DEFAULT_RADIUS, QueryError, names, validate
from .vocab import ALL_PLANNING_AREAS, LAND_USE_GROUPS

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
    ("above", ">"), ("over", ">"), ("more than", ">"), ("greater than", ">"),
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
    (r"\b(max|min)\w* (gpr|plot ratio)\b.{0,12}\d",
     "GPR condition not understood: say 'GPR at least 3' or 'GPR at most 3'"),
    (r"\b(smallest|lowest)\b", "only 'largest' and 'highest GPR' sorting is supported"),
]


def refuse(reason):
    return {"op": "refuse", "reason": reason}


def _find_name(text, candidates, after=""):
    """Longest candidate name found in text (optionally followed by `after`)."""
    best = None
    for c in candidates:
        if re.search(r"\b" + re.escape(c.lower()) + r"\b" + after, text):
            if best is None or len(c) > len(best):
                best = c
    return best


def _places_in(text, candidates):
    """All place names in the text, longest first, and the text without them."""
    found = set()
    for c in sorted(candidates, key=len, reverse=True):
        text, n = re.subn(r"\b" + re.escape(c.lower()) + r"\b", " ", text)
        if n:
            found.add(c)
    return found, text


def parse(question):
    t = " ".join(question.lower().replace("-", " ").split())
    raw = question.lower()
    for p in UNSAFE:
        if re.search(p, raw if p in (r";", r"--") else t):
            return refuse("read-only assistant: this looks like a request to change data or run code")
    for p in OUT_OF_SCOPE:
        if re.search(p, t):
            return refuse("out of scope: only Master Plan 2025 zoning, GPR and parcel area are available")
    for p, why in UNREADABLE:
        if re.search(p, t):
            return refuse(why)
    pas, szs, sts = names()
    q = {}
    # station: a known name followed by "mrt" or "station"
    st = _find_name(t, sts, after=r"\s+(mrt|station)")
    if st:
        m = re.search(NUM + r"\s*(km|kilometres?|kilometers?|m|metres?|meters?)\b", t)
        radius = DEFAULT_RADIUS
        if m:
            radius = float(m.group(1)) * (1000 if m.group(2).startswith("k") else 1)
        q["near"] = {"station": st, "radius_m": radius}
    elif re.search(r"\b(mrt|station)\b", t):
        return refuse("that MRT station is not in this extract (stations in "
                      "BISHAN and DOWNTOWN CORE only)")
    sz = _find_name(t, szs, after=r"\s+subzone") or \
        _find_name(t, {s for s in szs if s.endswith(" SUBZONE")})
    pa = _find_name(t, pas)
    bare = None if st else _find_name(t, szs)
    if not sz and pa and bare and len(bare) > len(pa) and pa.lower() in bare.lower():
        sz = bare  # e.g. "Bishan East" is a subzone, not the Bishan planning area
    if pa and not sz and not re.search(re.escape(pa.lower()) + r"\s+(mrt|station)", t):
        q["planning_area"] = pa
    if sz:
        q["subzone"] = sz
    elif bare and "planning_area" not in q:
        q["subzone"] = bare
    if not any(k in q for k in ("near", "planning_area", "subzone")):
        other = _find_name(t, set(ALL_PLANNING_AREAS) - pas)
        if other:
            return refuse(f"{other} is not in this extract (only BISHAN and DOWNTOWN CORE)")
        return refuse("please name a planning area, subzone or MRT station in the extract")
    # one place per query: a second one is refused, not dropped
    places, rest = _places_in(t, set(ALL_PLANNING_AREAS) | pas | szs | sts)
    if places - {pa, st, q.get("subzone")}:
        return refuse("one place per question: a planning area, a subzone ('Cecil subzone') or an MRT station")
    # land use: longest phrases first, each span consumed once; place names are already out
    # ("Prince Edward Road MRT" is not the ROAD code)
    lus = set()
    for phrase, codes in LAND_USE_GROUPS:
        if re.search(r"\b" + re.escape(phrase), rest):
            lus.update(codes)
            rest = re.sub(r"\b" + re.escape(phrase) + r"\w*", " ", rest)
    if lus:
        q["land_use"] = sorted(lus)
    # GPR threshold. The digit in "business 1" or "top 5" is neither a GPR nor a row limit
    nums = re.sub(r"\b(business|b) ?[12]\b", "business", t)
    g = re.sub(r"\btop \d+\b", " ", nums)
    m = re.search(r"\b(gpr|plot ratio)\b(.{0,40}?)" + NUM + NOT_A_GPR, g)
    if m:
        seg = m.group(2)
        for phrase, cmp in GPR_CMPS:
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
        elif re.search(r"\bhighest (gpr|plot ratio)\b", t):
            q["sort"] = "gpr_desc"
        m = re.search(r"\b(?:top\s+)?(\d+)\s+(?:largest|biggest|parcels|sites|plots)\b", nums) or \
            re.search(r"\btop\s+(\d+)\b", nums)
        if m:
            q["limit"] = int(m.group(1))
    try:
        return validate(q)
    except QueryError as e:
        return refuse(str(e))
