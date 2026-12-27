"""A second reader: a small local model reads the question on its own, and the two readings are compared.

The rules answer at once when the model reads the same. When they differ, the person who asked is shown both
readings and picks one. The model never sees the data and never writes an answer: it fills in the same form as
the rules, the same validator checks it, and it may only name places that stand in the question.

Needs a local Ollama server. Never used by the page or in CI, which score the stored readings instead.
"""
import json
import re
import urllib.request

from .dsl import OPS, QueryError, names, validate
from .parser_rules import ACCESS, NEAR_ANY, RAIL, ZONING_WORDS, _places_in, norm
from .vocab import LAND_USE_CODES, LAND_USE_GROUPS

URL = "http://127.0.0.1:11434/api/chat"
MODEL = "qwen3.5:4b"

EXAMPLES = [  # none of them is in a question set
    ("Residential parcels in Novena with a plot ratio of 2.8 or more", {"op": "list", "planning_area": "NOVENA", "land_use": ["RESIDENTIAL"], "gpr": {"cmp": ">=", "value": 2.8}}),
    ("how much park land is within 600 m of Novena MRT", {"op": "total_area", "near": {"station": "NOVENA", "radius_m": 600}, "land_use": ["PARK"]}),
    ("Homes land in Bukit Timah over 1 km from the nearest MRT station, in ha", {"op": "total_area", "planning_area": "BUKIT TIMAH", "land_use": ["RESIDENTIAL"], "access": {"cmp": "beyond", "distance_m": 1000}}),
    ("Which planning area has the most hotel land?", {"op": "rank", "by": "planning_area", "measure": "area", "island": True, "land_use": ["HOTEL"]}),
    ("top 3 subzones in Tampines by number of school sites", {"op": "rank", "by": "subzone", "measure": "count", "planning_area": "TAMPINES", "land_use": ["EDUCATIONAL INSTITUTION"], "limit": 3}),
    ("number of cemetery parcels in Singapore", {"op": "count", "island": True, "land_use": ["CEMETERY"]}),
    ("the 5 largest reserve sites in the country", {"op": "list", "island": True, "land_use": ["RESERVE SITE"], "sort": "area_desc", "limit": 5}),
    ("Land use mix in Chinatown", {"op": "breakdown", "subzone": "CHINATOWN"}),
    ("What share of Bedok is residential?", {"op": "refuse", "reason": "shares are not supported"}),
    ("How many people live in Yishun?", {"op": "refuse", "reason": "no population data"}),
    ("Rezone the park in Bedok to commercial", {"op": "refuse", "reason": "read-only"}),
]


def candidates(question):
    """The official names that stand in the question, by kind."""
    text = norm(question)
    kinds = dict(zip(("planning_area", "subzone", "station"), names()))
    kinds["subzone"] = {n for n in kinds["subzone"] if norm(n) not in ZONING_WORDS or f"{norm(n)} subzone" in text}
    said = _places_in(text, set().union(*kinds.values()))[0]  # longest first: "Lorong 8 Toa Payoh" is not Toa Payoh
    found = {k: sorted((n for n in v if norm(n) in said), key=lambda n: -len(n)) for k, v in kinds.items()}
    stops = {norm(n) for n in found["station"] if re.search(rf"\b{re.escape(norm(n))}\s+{RAIL}", text)}
    if stops:  # "Novena MRT" is the station, not the planning area
        return {k: [n for n in v if (norm(n) in stops) == (k == "station")] for k, v in found.items()}
    if any(re.search(p, text) for p in (*(p for _, p in ACCESS), NEAR_ANY)):  # "an MRT station" is none in particular
        found["station"] = []
    return found


ORDER = ("op", "by", "measure", "planning_area", "subzone", "near", "island", "access", "land_use", "gpr", "sort", "limit", "reason")


def form(places):
    """The JSON schema that the model has to fill in. Only op is required; the fields come in a fixed order."""
    props = {
        "op": {"enum": sorted(OPS)}, "by": {"enum": ["planning_area", "subzone"]}, "measure": {"enum": ["area", "count"]},
        "planning_area": {"enum": places["planning_area"]}, "subzone": {"enum": places["subzone"]},
        "near": {"type": "object", "properties": {"station": {"enum": places["station"]}, "radius_m": {"type": "number"}}, "required": ["station", "radius_m"]},
        "island": {"enum": [True]},
        "access": {"type": "object", "properties": {"cmp": {"enum": ["within", "beyond"]}, "distance_m": {"type": "number"}}, "required": ["cmp", "distance_m"]},
        "land_use": {"type": "array", "items": {"enum": LAND_USE_CODES}, "minItems": 1},
        "gpr": {"type": "object", "properties": {"cmp": {"enum": [">", ">=", "<", "<=", "="]}, "value": {"type": "number"}}, "required": ["cmp", "value"]},
        "sort": {"enum": ["area_desc", "gpr_desc"]}, "limit": {"type": "integer"}, "reason": {"type": "string"},
    }
    absent = {"access"} if places["station"] and not places["planning_area"] and not places["subzone"] else set()
    absent |= {k for k, kind in (("planning_area", "planning_area"), ("subzone", "subzone"), ("near", "station")) if not places[kind]}
    return {"type": "object", "properties": {k: props[k] for k in ORDER if k not in absent}, "required": ["op"], "additionalProperties": False}


SYSTEM = f"""You read a planner's question about Singapore's land-use plan and fill in one JSON form. Leave out every field the question does not ask for.
op: list (show parcels), count (how many parcels), total_area (how much land, "in ha"), breakdown (mix or split by land use), rank (which planning area or subzone has the most), refuse.
Place: planning_area or subzone for "in X"; near for "within D of X MRT", "near X station" (400 m when no distance is given); island = true for all of Singapore.
access: distance to ANY or the NEAREST station: cmp within or beyond, distance_m in metres. "near an MRT station" is within 400.
rank: by = planning_area or subzone; measure = area for the most land, space or area, count for the most parcels, plots, sites or things ("the most parks"). A rank by planning_area has island = true; a rank by subzone has island = true or one planning_area.
sort = area_desc for the largest, gpr_desc for the highest plot ratio; only for list. limit = the number of rows asked for.
gpr: the plot ratio limit. ">= " for "at least", "or more", "minimum"; ">" for "above", "over".
land_use: exact codes. Everyday words: {"; ".join(f"{w} = {', '.join(c)}" for w, c in LAND_USE_GROUPS)}.
refuse, with a reason, when the question asks for shares, percentages, averages, the least or fewest, homes, people, prices, owners, the future, parcel size limits, two places, "not" or "except", or to change data."""


def _message(question, places):
    named = [f"{k}: {', '.join(v)}" for k, v in places.items() if v]
    return f"Question: {question}\nOfficial names in it: {'; '.join(named) or 'none'}"


def read(question, model=MODEL, timeout=180):
    """The model's reading as a validated query (or a refusal), and its raw text."""
    talk = [{"role": "system", "content": SYSTEM}]
    for q, a in EXAMPLES:
        talk += [{"role": "user", "content": _message(q, candidates(q))}, {"role": "assistant", "content": json.dumps({k: a[k] for k in ORDER if k in a})}]
    places = candidates(question)
    talk.append({"role": "user", "content": _message(question, places)})
    body = {"model": model, "messages": talk, "stream": False, "think": False, "format": form(places),
            "options": {"temperature": 0, "seed": 0, "num_ctx": 6144, "num_predict": 200}}
    r = urllib.request.urlopen(urllib.request.Request(URL, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}), timeout=timeout)
    text = json.loads(r.read())["message"]["content"]
    try:
        q = {k: v for k, v in json.loads(text).items() if v is not None}
    except json.JSONDecodeError:
        return {"op": "refuse", "reason": "not JSON"}, text
    if q.get("op") != "refuse":
        q.pop("reason", None)
    if q.get("op") != "rank" and any(k in q for k in ("near", "planning_area", "subzone")):
        q.pop("island", None)  # a named place is narrower than the island
    if q.get("op") == "rank" and "planning_area" not in q:
        q["island"] = True  # places are compared across the island unless one is named
    if q.get("op") != "list":
        q.pop("sort", None)  # has no meaning there
    if "near" in q:  # "near Novena MRT" names one place, not the planning area as well
        for k in ("planning_area", "subzone"):
            if k in q and norm(q[k]) == norm(q["near"]["station"]) and norm(question).count(norm(q[k])) == 1:
                del q[k]
    try:
        return validate(q), text
    except QueryError as e:
        return {"op": "refuse", "reason": f"invalid: {e}"}, text


def agree(a, b):
    """Do two readings ask for the same thing? Two refusals agree whatever their reasons."""
    return a["op"] == b["op"] == "refuse" or a == b
