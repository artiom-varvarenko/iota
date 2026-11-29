"""The phrase-store replay: the saved result matches a fresh one, and the replay keeps the engine's rule."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "eval"))

import harness  # noqa: E402
import phrase_day  # noqa: E402

SAVED = ROOT / "eval/results/phrase_day_saved.json"


def _pairs() -> list[dict]:
    return [json.loads(line) for line in phrase_day.PAIRS.read_text(encoding="utf-8").splitlines() if line]


def test_the_saved_replay_matches_a_fresh_one() -> None:
    saved = json.loads(SAVED.read_text(encoding="utf-8"))
    rows = harness.load_rows(ROOT / harness.DEFAULT_TEST)
    fresh = phrase_day.run(phrase_day.saved_candidates(rows, _pairs()))
    fresh["command"] = saved["command"]
    assert fresh == saved, "run: uv run python eval/phrase_day.py"


def test_the_counts_add_up() -> None:
    s = json.loads(SAVED.read_text(encoding="utf-8"))["summary"]
    for name, part in s.items():
        first = part["said_before_first_with_rule"]
        assert first == part["said_before_first_with_rule_right"] + part["said_before_first_with_rule_wrong"]
        assert part["turns_with_a_said_before_sentence"] <= part["turns"], name
    pairs = s["same letters, another question"]
    assert pairs["turns"] == pairs["turns_with_a_said_before_sentence"] == 60
    assert pairs["said_before_first_with_rule_right"] == 0  # the stored sentence is the other side's


def test_after_another_question_the_model_leads_and_without_a_heard_line_the_store_does() -> None:
    cand = {"ranked": [["the", "check", "please"]], "extra": []}
    turn = {"id": "t", "heard": "Would you like the bill?", "target": ["the", "check", "please"]}
    got = phrase_day.judge(turn, [["the", "coffee", "please"]], cand)
    assert got["with_rule"][:2] == ["the check please", "the coffee please"]
    assert got["with_rule_first_source"] == "model"
    assert got["without_rule"][0] == "the coffee please"
    got = phrase_day.judge({**turn, "heard": None}, [["the", "coffee", "please"]], cand)
    assert got["with_rule_first_source"] == "phrase"
