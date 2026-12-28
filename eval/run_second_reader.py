"""Does a second reader help? The local model reads the two unseen island sets once; its readings are compared
with those that the rules gave on THEIR first run (results/eval_island*_rules_first_run.json).

python eval/run_second_reader.py            reads with the model (Ollama) and writes results/second_reader.json
python eval/run_second_reader.py --score    scores the stored readings again, without the model
"""
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "eval")]
os.environ["SGMP_DATA"] = "island"
from compute_expected import answer, island  # noqa: E402

from sgmp.scoring import score_item  # noqa: E402
from sgmp.second_reader import MODEL, agree, read  # noqa: E402

OUT = ROOT / "results" / "second_reader.json"
SETS = ("island", "island2")


def questions():
    for s in SETS:
        rules = json.loads((ROOT / "results" / f"eval_{s}_rules_first_run.json").read_text(encoding="utf-8"))["outcomes"]
        for o in rules:
            yield {"id": o["id"], "question": o["question"], "gold": o.get("gold", {"op": "refuse"}), "rules": o["parsed"]}


def score(rows):
    parcels, stations = island()

    def right(gold, parsed):
        key = {} if gold["op"] == "refuse" else {"op": gold["op"], "answer": answer(gold, parcels, stations)}
        return score_item({"refuse": gold["op"] == "refuse"}, key, parsed)[0] in ("correct", "refused")
    for r in rows:
        r["rules_right"], r["model_right"], r["agree"] = right(r["gold"], r["rules"]), right(r["gold"], r["model"]), agree(r["rules"], r["model"])
    same, differ = [r for r in rows if r["agree"]], [r for r in rows if not r["agree"]]
    return {
        "model": MODEL, "n": len(rows), "rules_right": sum(r["rules_right"] for r in rows), "model_right": sum(r["model_right"] for r in rows),
        "agree": len(same), "agree_right": sum(r["rules_right"] for r in same), "differ": len(differ),
        "differ_one_right": sum(r["rules_right"] or r["model_right"] for r in differ),
        "rules_wrong": sum(not r["rules_right"] for r in rows), "rules_wrong_and_flagged": sum(not r["rules_right"] for r in differ),
        "right_if_the_user_picks": sum(r["rules_right"] for r in same) + sum(r["rules_right"] or r["model_right"] for r in differ)}


def main():
    if "--score" in sys.argv:
        rows = json.loads(OUT.read_text(encoding="utf-8"))["rows"]
    else:
        rows = []
        for q in questions():
            t = time.perf_counter()
            q["model"], q["raw"] = read(q["question"])
            q["seconds"] = round(time.perf_counter() - t, 1)
            rows.append(q)
            print(q["id"], "same" if agree(q["rules"], q["model"]) else "DIFFERENT", q["seconds"], flush=True)
    s = score(rows)
    s["median_seconds"] = sorted(r["seconds"] for r in rows)[len(rows) // 2]
    OUT.write_text(json.dumps(s | {"rows": rows}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(s))


if __name__ == "__main__":
    main()
