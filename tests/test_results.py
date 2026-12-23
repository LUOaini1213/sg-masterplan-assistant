"""The committed results/ files must still follow from the committed code, data and stored parses.
The README is generated from them, so a stale file here would be a wrong number there."""
import json
import sys

import pytest
from shapely.geometry import Point, shape

from conftest import ROOT, _load

import build_readme
import make_examples
from sgmp.cli import ask
from sgmp.parser_rules import parse
from sgmp.render import query_text
from sgmp.scoring import score_item, summarise

sys.path.insert(0, str(ROOT / "eval"))
import compute_expected  # noqa: E402

FILES = ["eval_main_rules", "eval_main_rules_first_run", "eval_main_llm",
         "eval_heldout_rules", "eval_heldout_rules_first_run", "eval_heldout_llm",
         "eval_main_llm_rerun", "eval_heldout_llm_rerun"]


def _result(name):
    return json.loads((ROOT / "results" / f"{name}.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("name", FILES)
def test_stored_parses_rescore_to_the_reported_figures(name):
    items, expected = _load(*compute_expected.SETS["heldout" if "heldout" in name else "main"])
    res = _result(name)
    assert [o["id"] for o in res["outcomes"]] == [it["id"] for it in items]
    outs = []
    for it, o in zip(items, res["outcomes"]):
        assert (o["question"], o["refuse"], o.get("gold")) == (it["question"], bool(it.get("refuse")), it.get("gold"))
        outs.append({**o, "outcome": score_item(it, expected[it["id"]], o["parsed"])[0]})
    assert outs == res["outcomes"]
    s = summarise(outs)
    assert {k: res[k] for k in s} == s


@pytest.mark.parametrize("name", ["eval_main_rules", "eval_heldout_rules"])
def test_rules_results_come_from_the_current_parser(name):
    assert [o["id"] for o in _result(name)["outcomes"] if parse(o["question"]) != o["parsed"]] == []


def test_answer_keys_are_what_compute_expected_gives():
    parcels = [(f["properties"], shape(f["geometry"])) for f in compute_expected.features("landuse")]
    stations = {f["properties"]["STATION"]: Point(f["geometry"]["coordinates"])
                for f in compute_expected.features("mrt_stations")}
    for files in compute_expected.SETS.values():
        items, expected = _load(*files)
        assert set(expected) == {it["id"] for it in items}
        for it in items:
            if not it.get("refuse"):
                got = compute_expected.answer(it["gold"], parcels, stations)
                key = expected[it["id"]]["answer"]
                assert got == (pytest.approx(key) if not isinstance(key, list) else key), it["id"]


def test_examples_match_the_code():
    committed = _result("examples")
    assert [r["question"] for r in committed] == make_examples.QUESTIONS
    for i, old in enumerate(committed, 1):
        res, name = ask(old["question"])
        assert make_examples.row(old["question"], res) == old
        txt = (ROOT / "docs/examples" / str(i) / "query.txt").read_text(encoding="utf-8")
        assert txt == query_text(old["question"], res, name)


def test_same_query_is_stricter_than_execution_accuracy():
    # e.g. A02: the wrong land-use codes still give the key's answer, because it is zero
    a02 = next(o for o in _result("eval_main_llm")["outcomes"] if o["id"] == "A02")
    assert a02["outcome"] == "correct" and sorted(a02["parsed"]["land_use"]) != sorted(a02["gold"]["land_use"])
    for name in FILES:
        n, total = map(int, build_readme.same_query(f"{name}.json").split("/"))
        assert total == _result(name)["n_answerable"] and n <= _result(name)["n_correct"]
