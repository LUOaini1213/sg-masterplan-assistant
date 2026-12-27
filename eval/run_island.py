"""The third to sixth question sets: the whole island, written without sight of the parser, asked once.

python eval/run_island.py [--set island2 | island3 | island4] [--out NAME]     writes results/NAME.json (default eval_<set>_rules)

The answer key comes from compute_expected.py (plain shapely, none of this tool's code).
"""
import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "eval")]
os.environ["SGMP_DATA"] = "island"
from compute_expected import answer, island  # noqa: E402

from sgmp import parser_rules  # noqa: E402
from sgmp.scoring import AREA_RTOL, score_item, summarise  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", choices=["island", "island2", "island3", "island4"], default="island")
    ap.add_argument("--out")
    a = ap.parse_args()
    a.out = a.out or f"eval_{a.set}_rules"
    f = ROOT / "eval" / f"{a.set}_questions.jsonl"
    items = [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()]
    parcels, stations = island()
    parser_rules.parse("count parcels in Bedok")  # loads the data, so that the times below are those of a question
    outcomes, secs = [], []
    for it in items:
        gold, refuse = it["gold"], it["gold"]["op"] == "refuse"
        t0 = time.perf_counter()
        parsed = parser_rules.parse(it["question"])
        key = {} if refuse else {"op": gold["op"], "answer": answer(gold, parcels, stations)}
        t1 = time.perf_counter()
        outcome, detail = score_item({"refuse": refuse}, key, parsed)
        secs.append(time.perf_counter() - t1)
        outcomes.append({"id": it["id"], "question": it["question"], "refuse": refuse, "outcome": outcome,
                         "detail": detail, "parsed": parsed} | ({} if refuse else {"gold": gold, "same_query": parsed == gold}))
    s = summarise(outcomes) | {
        "parser": "rules", "question_set": a.set, "area_rtol": AREA_RTOL,
        "questions_sha256": hashlib.sha256(f.read_bytes().replace(b"\r\n", b"\n")).hexdigest(),
        "median_seconds_to_run_a_query": round(sorted(secs)[len(secs) // 2], 3), "slowest_seconds": round(max(secs), 3),
        "data": json.loads((ROOT / "data" / "island" / "MANIFEST.json").read_text(encoding="utf-8"))["counts"],
        "outcomes": outcomes}
    (ROOT / "results" / f"{a.out}.json").write_text(json.dumps(s, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({k: v for k, v in s.items() if k not in ("failures", "outcomes")}))


if __name__ == "__main__":
    main()
