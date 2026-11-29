"""eval/leakage_check.py: exact overlap, near duplicates one word apart, and scores without them."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "eval"))

import leakage_check  # noqa: E402


def pair(heard: str, typed: str, answer: str) -> tuple[str, str]:
    return f"Heard: {heard}\nTyped: {typed}", answer


def w(text: str) -> tuple[str, ...]:
    return leakage_check.words(text)


def test_within_one_word() -> None:
    one = leakage_check.within_one_word
    assert one(w("could you help me get up"), w("can you help me get up"))  # replaced
    assert one(w("just water for now"), w("just water for now thanks"))  # added at the end
    assert one(w("i need to go to the bathroom"), w("need to go to the bathroom"))  # dropped at the start
    assert one(w("yes but my feet are still cold"), w("yes but my feet are cold"))  # dropped inside
    assert one(w("No, it's free!"), w("no it's free"))  # case and punctuation do not count
    assert not one(w("could you help me get up"), w("can you help him get up"))  # two words
    assert not one(w("i feel fine"), w("i feel fine today thanks"))


def test_near_duplicates_and_the_same_typed_line() -> None:
    train = [
        pair("(nothing)", "c y h m g u", "can you help me get up"),
        pair("Is this seat taken?", "n i i f", "no it is free"),
    ]
    test = [
        pair("(nothing)", "c y h m g u", "could you help me get up"),  # near, same Typed line
        pair("Is this seat taken?", "n i i n", "no it is not"),  # near answer, other Typed line
        pair("What time is it?", "i i n", "it is noon"),  # nothing near
    ]
    r = leakage_check.near_duplicates(train, test)
    assert r["near_answer_rows"] == [0, 1]
    assert r["near_answer_same_typed_rows"] == [0]
    assert r["near_input_rows"] == [0, 1]  # each input is one word from a training input
    assert r["near_answer_examples"][0]["train_answer"] == "can you help me get up"


def test_scores_are_recounted_without_the_dropped_rows(tmp_path: Path) -> None:
    test = [pair("Hi", "h t", "hello there"), pair("Hi", "h y", "hello you"), pair("Hi", "h f", "hi friend")]
    check = tmp_path / "check.json"
    check.write_text(json.dumps({"rows": [
        {"reference": "hello there", "local": "hello there", "platform": "hello there"},
        {"reference": "hello you", "local": "hello you", "platform": "hi you"},
        {"reference": "hi friend", "local": "hi fred", "platform": "hi friend"},
    ]}))  # fmt: skip
    got = leakage_check.scores_without(check, test, drop={0})
    assert got == {
        "rows": 3,
        "rows_without_near": 2,
        "local_exact": 2,
        "local_exact_without_near": 1,
        "platform_exact": 2,
        "platform_exact_without_near": 1,
    }
    score = tmp_path / "local_score.json"
    score.write_text(json.dumps({"rows": [
        {"index": 0, "exact1": True, "exact3": True},
        {"index": 2, "exact1": False, "exact3": True},
    ]}))  # fmt: skip
    got = leakage_check.scores_without(score, test, drop={0})
    assert got["rows_without_near"] == 1
    assert got["exact3_without_near"] == 1 and got["exact1_without_near"] == 0


def test_saved_sentence_result_matches_its_own_row_lists() -> None:
    root = Path(__file__).resolve().parents[1]
    data = json.loads((root / "eval/results/leakage_initials-expand.json").read_text(encoding="utf-8"))
    assert data["near_answers_in_train"] == len(data["near_answer_rows"])
    assert data["near_answers_same_typed_in_train"] == len(data["near_answer_same_typed_rows"])
    assert set(data["near_answer_same_typed_rows"]) <= set(data["near_answer_rows"])
    check = root / "eval/results/check_4b-q6k-lora-vulkan_greedy-grammar.json"
    test = leakage_check.read_pairs(root / "models/initials-expand/test.jsonl")
    recount = leakage_check.scores_without(check, test, set(data["near_answer_rows"]))
    saved = data["scores_without_near_answers"]["eval/results/check_4b-q6k-lora-vulkan_greedy-grammar.json"]
    assert recount == saved
