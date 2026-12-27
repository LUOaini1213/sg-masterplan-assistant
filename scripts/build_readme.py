"""Generate README.md from docs/README.template.md and the JSON files in results/.

Placeholders:
  {{file.json:dotted.key}}        value as stored
  {{file.json:dotted.key|pct}}    fraction shown as a percentage with one decimal
  {{file.json:dotted.key|ha}}     square metres shown as hectares with two decimals
  {{file.json:dotted.key|n}}      whole number with thousands separators
  {{failures:file.json}}          markdown table of the failure cases in that results file
  {{mutants:file.json}}           markdown table of the mutants in that results file
  {{same_query:file.json}}        answerable questions whose parsed query equals the key's query

python scripts/build_readme.py           write README.md
python scripts/build_readme.py --check   exit 1 if README.md is stale
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "docs" / "README.template.md"
PLACEHOLDER = re.compile(r"\{\{([^}]+)\}\}")


def _get(obj, dotted):
    for part in dotted.split("."):
        obj = obj[int(part)] if isinstance(obj, list) else obj[part]
    return obj


def _results(name):
    return json.loads((ROOT / "results" / name).read_text(encoding="utf-8"))


def fmt(val, kind):
    if kind == "pct":
        val = val * 100
        return f"{val:.1f}%"
    if kind == "about":
        return f"{round(val / 100) * 100:,}"
    if kind == "whole_pct":
        return f"{val:.0%}"
    if kind == "ha":
        return f"{val / 1e4:,.2f}"
    if kind == "n":
        return f"{val:,}"
    return str(val)


def _cell(s):
    return str(s).replace("|", "/").replace("\n", " ")


def failures_table(name):
    rows = _results(name)["failures"]
    if not rows:
        return "_No failures._"
    out = ["| id | question | outcome | what the parser produced |", "|---|---|---|---|"]
    for r in rows:
        out.append(f"| {r['id']} | {_cell(r['question'])} | {r['outcome']} | `{_cell(json.dumps(r['parsed']))}` |")
    return "\n".join(out)


def mutants_table(name):
    out = ["| id | planted bug | result |", "|---|---|---|"]
    for r in _results(name)["mutants"]:
        out.append(f"| {r['id']} | {_cell(r['description'])} | {r['status']} |")
    return "\n".join(out)


def same_query(name):
    """Stricter than execution accuracy: the query itself, not only its result, matches the key."""
    def norm(q):
        return {**q, "land_use": sorted(q["land_use"])} if "land_use" in q else q
    rows = [o for o in _results(name)["outcomes"] if not o["refuse"]]
    return f"{sum(norm(o['parsed']) == norm(o['gold']) for o in rows)}/{len(rows)}"


UNSEEN = [f"eval_{s}_rules_first_run.json" for s in ("heldout", "island", "island2", "island3", "island4")]


def unseen(key):
    """Added up over the first runs of all sets that were written without sight of the parser."""
    keys = ("n_answerable", "n_refusal_items") if key == "n_all" else (key,)
    return str(sum(_results(f)[k] for f in UNSEEN for k in keys))


def walk_table(rows):
    out = ["| Planning area | Land for homes | Within 800 m in a straight line | Within 800 m on foot |", "|---|---|---|---|"]
    big = sorted((r for r in _results("walk.json")["areas"] if r["ha"] >= 200), key=lambda r: r["walk"] - r["line"])
    for r in big[:int(rows)]:
        out.append(f"| {r['area'].title()} | {r['ha']:,.0f} ha | {r['line']:.0%} | about {r['walk']:.0%} ({r['walk_low']:.0%} to {r['walk_high']:.0%}) |")
    return "\n".join(out)


def walk_gap():
    w = _results("walk.json")["within"]["800"]
    return f"{w['line'] - w['walk_high']:.0%} to {w['line'] - w['walk_low']:.0%}"


def wordings():
    return str(sum(1 for _ in (ROOT / "tests_island" / "wordings.jsonl").open(encoding="utf-8")))


def render(template):
    def sub(m):
        spec = m.group(1).strip()
        if spec.startswith("failures:"):
            return failures_table(spec.split(":", 1)[1])
        if spec.startswith("mutants:"):
            return mutants_table(spec.split(":", 1)[1])
        if spec.startswith("unseen:"):
            return unseen(spec.split(":", 1)[1])
        if spec.startswith("walk_table:"):
            return walk_table(spec.split(":", 1)[1])
        if spec == "walk_gap:":
            return walk_gap()
        if spec == "wordings:":
            return wordings()
        if spec.startswith("same_query:"):
            return same_query(spec.split(":", 1)[1])
        path, _, kind = spec.partition("|")
        name, key = path.split(":", 1)
        return fmt(_get(_results(name), key), kind)
    return PLACEHOLDER.sub(sub, template)


def main():
    text = render(TEMPLATE.read_text(encoding="utf-8"))
    readme = ROOT / "README.md"
    if "--check" in sys.argv:
        if not readme.exists() or readme.read_text(encoding="utf-8") != text:
            print("README.md is stale: run python scripts/build_readme.py")
            return 1
        return 0
    readme.write_text(text, encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
