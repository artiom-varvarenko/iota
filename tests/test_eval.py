"""The evaluation scripts: row parsing, groups and the key-press simulator, against a scripted engine."""

from __future__ import annotations

import json
import sys
from collections.abc import Sequence
from pathlib import Path

import pytest
from conftest import make_suggestion

from oneletter.state import Suggestion

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "eval"))

import harness  # noqa: E402
import keypress_sim  # noqa: E402
import local_score  # noqa: E402


def row(sentence: str, typed: str, heard: str | None = "Do you want something to drink?") -> harness.Row:
    obj = {
        "messages": [
            {"role": "user", "content": f"Heard: {heard or '(nothing)'}\nTyped: {typed}"},
            {"role": "assistant", "content": sentence},
        ]
    }
    return harness.parse_row(0, obj)


class ScriptedEngine:
    """Answers suggest() from a list of rounds and alternatives() from a dict; records every call."""

    def __init__(self, rounds: list[list[str]], alts: dict[int, list[str]] | None = None) -> None:
        self.rounds = rounds
        self.alts = alts or {}
        self.suggest_calls: list[list[str]] = []
        self.alt_calls: list[tuple[list[str], list[str], int]] = []

    async def suggest(self, heard: str | None, tokens: Sequence[str], k: int = 3) -> list[Suggestion]:
        self.suggest_calls.append(list(tokens))
        n = min(len(self.suggest_calls), len(self.rounds)) - 1
        return [make_suggestion(s) for s in self.rounds[n]][:k] if self.rounds else []

    async def alternatives(
        self, heard: str | None, tokens: Sequence[str], words: Sequence[str], index: int, k: int = 6
    ) -> list[str]:
        self.alt_calls.append((list(tokens), list(words), index))
        return self.alts.get(index, [])[:k]


TEA = "i would like a cup of tea please"


def test_parse_row_and_groups() -> None:
    r = row("I'd like Tea, please!", "i'd l tea p")
    assert r.target == ["i'd", "like", "tea", "please"]
    assert r.tokens == ["i'd", "l", "tea", "p"]
    assert harness.groups(r) == {
        "heard": "other spoke first",
        "typed": "with whole words",
        "length": "2-4 words",
    }
    r2 = row("can you open the window", "c y o t w", heard=None)
    assert r2.heard is None
    assert harness.groups(r2) == {"heard": "user starts", "typed": "letters only", "length": "5-6 words"}
    assert harness.groups(row(TEA, "i w l a c o t p"))["length"] == "7-9 words"


def test_parse_row_rejects_a_mismatch() -> None:
    with pytest.raises(ValueError):
        row("i would like tea", "i w l c")


def test_load_rows_with_limit(tmp_path: Path) -> None:
    lines = [
        json.dumps({"messages": [{"role": "user", "content": f"Heard: Hi\nTyped: h {w[0]}"},
                                 {"role": "assistant", "content": f"hello {w}"}]})
        for w in ["there", "you", "friend"]
    ]  # fmt: skip
    path = tmp_path / "t.jsonl"
    path.write_text("\n".join(lines) + "\n\n")
    assert [r.sentence for r in harness.load_rows(path)] == ["hello there", "hello you", "hello friend"]
    assert len(harness.load_rows(path, limit=2)) == 2


async def test_right_at_first_look_costs_letters_plus_one_tap() -> None:
    engine = ScriptedEngine([["i want lots", TEA, "i will leave"]])
    r = await keypress_sim.simulate_row(engine, row(TEA, "i w l a c o t p"))
    assert r.first_look and r.outcome == "first look"
    assert r.presses == 8 + 1
    assert r.full_chars == len(TEA)
    assert r.corrections == 0
    assert engine.alt_calls == []


async def test_correction_through_an_alternative() -> None:
    wrong = "i want lots and cups of tea please"
    engine = ScriptedEngine([[wrong, "x", "y"], [TEA]], alts={1: ["will", "would"]})
    r = await keypress_sim.simulate_row(engine, row(TEA, "i w l a c o t p"))
    assert r.outcome == "corrected" and not r.first_look
    # 8 letters, tap the wrong word, tap the right alternative, tap the sentence.
    assert r.presses == 8 + 1 + 1 + 1
    assert engine.alt_calls == [(list("iwlacotp"), wrong.split(), 1)]
    # The second suggest call has the fixed prefix as whole words (a one-letter word locked in upper case,
    # as the app's `alt` stores it) and the rest as typed.
    assert engine.suggest_calls[1] == ["I", "would", "l", "a", "c", "o", "t", "p"]


async def test_correction_by_typing_the_word_when_no_alternative_fits() -> None:
    engine = ScriptedEngine([["i would love a cup of tea please"], [TEA]], alts={2: ["love", "leave"]})
    r = await keypress_sim.simulate_row(engine, row(TEA, "i w l a c o t p"))
    assert r.outcome == "corrected"
    # 8 letters, tap the wrong word, word key + "like" + submit, tap the sentence.
    assert r.presses == 8 + 1 + (1 + len("like") + 1) + 1
    assert r.steps[2].presses == len("like") + 2
    assert [s.action for s in r.steps] == ["type", "correct", "type_word", "say"]


async def test_several_corrections_in_order() -> None:
    engine = ScriptedEngine(
        [
            ["i want lots and cups of tea please"],
            ["i would love a cup of tea please"],
            [TEA],
        ],
        alts={1: ["would"], 2: ["like"]},
    )
    r = await keypress_sim.simulate_row(engine, row(TEA, "i w l a c o t p"))
    assert r.corrections == 2
    assert r.presses == 8 + 2 + 2 + 1
    assert engine.suggest_calls[2][:3] == ["I", "would", "like"]


async def test_whole_words_typed_count_their_length() -> None:
    engine = ScriptedEngine([["something cold was big", "something cold would be great"]])
    r = await keypress_sim.simulate_row(engine, row("something cold would be great", "s cold w b g"))
    assert r.presses == 1 + 4 + 1 + 1 + 1 + 1


async def test_no_suggestion_means_typing_in_full() -> None:
    engine = ScriptedEngine([[]])
    r = await keypress_sim.simulate_row(engine, row(TEA, "i w l a c o t p"))
    assert r.outcome == "typed in full"
    assert r.presses == 8 + len(TEA)
    assert r.saved < 0


async def test_engine_that_never_gets_it_right_stops() -> None:
    # The engine ignores fixes and repeats the same wrong sentence: the user gives up instead of looping.
    engine = ScriptedEngine([["i want lots and cups of tea please"]], alts={1: ["would"]})
    r = await keypress_sim.simulate_row(engine, row(TEA, "i w l a c o t p"))
    assert r.outcome == "typed in full"
    assert len(engine.suggest_calls) <= len(TEA.split()) + 1


async def test_engine_error_counts_as_typed_in_full() -> None:
    class Broken(ScriptedEngine):
        async def suggest(self, heard, tokens, k=3):  # type: ignore[override]
            raise TimeoutError("model too slow")

    r = await keypress_sim.simulate_row(Broken([]), row(TEA, "i w l a c o t p"))
    assert r.outcome == "typed in full" and r.error and "TimeoutError" in r.error


def test_first_wrong() -> None:
    assert keypress_sim.first_wrong(["a", "b", "c"], ["a", "x", "c"]) == 1
    assert keypress_sim.first_wrong(["a", "b"], ["a", "b"]) is None
    assert keypress_sim.first_wrong(["a"], ["a", "b"]) == 1


def test_summary_and_groups() -> None:
    rows = [row(TEA, "i w l a c o t p"), row("can you open the window", "c y o t w", heard=None)]
    results = [
        keypress_sim.SimResult(0, TEA, 9, 32, True, "first look", 0),
        keypress_sim.SimResult(1, "can you open the window", 12, 23, False, "corrected", 1),
    ]
    grouped = harness.by_group(rows, results, keypress_sim.summarise)
    assert grouped["overall"]["rows"] == 2
    assert grouped["overall"]["saved"] == pytest.approx(1 - 21 / 55)
    assert grouped["overall"]["first_look"] == 0.5
    assert grouped["heard"]["user starts"]["rows"] == 1
    assert "with whole words" not in grouped["typed"]
    md = keypress_sim.markdown(
        harness.Setup(engine=None, model="scripted", settings={"samples": 0}, closers=[]), "t.jsonl", grouped
    )
    assert "| **overall** | 2 |" in md and "user starts" in md


async def test_local_score_exact_at_one_and_three() -> None:
    r = row(TEA, "i w l a c o t p")
    hit1 = await local_score.score_row(ScriptedEngine([[TEA, "x"]]), r)
    hit3 = await local_score.score_row(ScriptedEngine([["x", "y", TEA]]), r)
    miss = await local_score.score_row(ScriptedEngine([["x", "y", "z", TEA]]), r)
    assert (hit1.exact1, hit1.exact3) == (True, True)
    assert (hit3.exact1, hit3.exact3) == (False, True)
    assert (miss.exact1, miss.exact3) == (False, False)
    summary = local_score.summarise([hit1, hit3, miss])
    assert summary["exact1"] == pytest.approx(1 / 3) and summary["exact3"] == pytest.approx(2 / 3)


def test_safe_label() -> None:
    assert harness.safe_label("/models/de517c36 tuned-2b.gguf") == "de517c36-tuned-2b.gguf"
    assert harness.safe_label("../..") == "model"


async def test_correction_past_a_locks_it() -> None:
    engine = ScriptedEngine([["i would like a can of tea please"], [TEA]], alts={4: ["cup"]})
    await keypress_sim.simulate_row(engine, row(TEA, "i w l a c o t p"))
    assert engine.suggest_calls[1] == ["I", "would", "like", "A", "cup", "o", "t", "p"]


class EarlyEngine(ScriptedEngine):
    async def suggest(self, heard, tokens, k=3, *, early=None):  # noqa: ANN001
        if early is not None:
            early([make_suggestion(TEA)])
        return [make_suggestion(s) for s in ("x", "y", TEA)]


async def test_local_score_with_fill_times_the_first_list() -> None:
    r = await local_score.score_row(EarlyEngine([]), row(TEA, "i w l a c o t p"), fill=True)
    assert r.exact3 and r.first_seconds <= r.seconds
    s = local_score.summarise([r])
    assert "median_first_seconds" in s and "filled_rows" in s


def test_corrections_are_split_into_taps_only_and_with_a_typed_word() -> None:
    S = keypress_sim.Step
    taps = keypress_sim.SimResult(0, TEA, 11, 32, False, "corrected", 1,
                                  [S("type", 8), S("correct", 1), S("alt", 1), S("say", 1)])
    typed = keypress_sim.SimResult(1, TEA, 15, 32, False, "corrected", 1,
                                   [S("type", 8), S("correct", 1), S("type_word", 6), S("say", 1)])
    first = keypress_sim.SimResult(2, TEA, 9, 32, True, "first look", 0, [S("type", 8), S("say", 1)])
    s = keypress_sim.summarise([taps, typed, first])
    assert s["corrected"] == pytest.approx(2 / 3)
    assert s["corrected_taps_only"] == pytest.approx(1 / 3)
    assert s["corrected_with_typed_word"] == pytest.approx(1 / 3)
    assert s["typed_words_per_sentence"] == pytest.approx(1 / 3)  # fmt: skip


def _write_test_set(path: Path, sentences: list[tuple[str, str]]) -> None:
    lines = [
        json.dumps({"messages": [{"role": "user", "content": f"Heard: Hi\nTyped: {t}"},
                                 {"role": "assistant", "content": s}]})
        for s, t in sentences
    ]  # fmt: skip
    path.write_text("\n".join(lines) + "\n")


async def test_keypress_summary_is_recomputed_from_saved_rows_without_a_model(tmp_path: Path) -> None:
    test = tmp_path / "t.jsonl"
    _write_test_set(test, [(TEA, "i w l a c o t p"), ("hello there", "h t")])
    S = keypress_sim.Step
    results = [
        keypress_sim.SimResult(0, TEA, 15, 32, False, "corrected", 1,
                               [S("type", 8), S("correct", 1), S("type_word", 6), S("say", 1)]),
        keypress_sim.SimResult(1, "hello there", 3, 11, True, "first look", 0, [S("type", 2), S("say", 1)]),
    ]  # fmt: skip
    saved = tmp_path / "keypress_sim_x.json"
    old = {"overall": {"rows": 2, "corrected": 0.5}}
    saved_rows = [keypress_sim.to_json(r) for r in results]
    saved.write_text(json.dumps({"model": "m", "test": "t.jsonl", "settings": {"samples": 6},
                                 "summary": old, "rows": saved_rows}))  # fmt: skip
    (tmp_path / "keypress_sim_x.md").write_text("# x\n\n- Run at: 2026-11-29 01:47 CET\n")
    assert await keypress_sim.main(["--from-saved", str(saved), "--test", str(test)]) == 0
    payload = json.loads(saved.read_text())
    assert payload["rows"] == [keypress_sim.to_json(r) for r in results]  # rows untouched
    assert payload["summary"]["overall"]["corrected_with_typed_word"] == 0.5
    assert payload["run_at"] == "2026-11-29 01:47 CET"
    md = (tmp_path / "keypress_sim_x.md").read_text()
    assert "Run at: 2026-11-29 01:47 CET" in md and "Fixed with a typed word" in md


def test_local_score_counts_suggestions_shown_and_rows_over_the_app_limit() -> None:
    R = local_score.ScoreResult
    rows = [
        R(0, TEA, [TEA], True, True, 0.6, 0.6),
        R(1, TEA, ["x", TEA], False, True, 1.9, 0.8),  # a hit in place 2 of a row slower than the app's limit
        R(2, TEA, ["x", "y", "z"], False, False, 1.2, 0.7),
    ]
    s = local_score.summarise(rows)
    assert s["shown"] == {"0": 0, "1": 1, "2": 1, "3": 1}
    assert s["mean_shown"] == pytest.approx(2.0)
    assert s["app_budget_seconds"] == 1.5
    assert s["rows_over_app_budget"] == 1 and s["first_list_over_app_budget"] == 0
    assert s["exact3_hits_below_first_in_rows_over_app_budget"] == 1


async def test_app_budget_keeps_the_app_time_limits() -> None:
    from oneletter.engine import ALT_TIMEOUT, SUGGEST_BUDGET  # noqa: PLC0415

    parser = __import__("argparse").ArgumentParser()
    harness.add_common_args(parser)
    raised = await harness.build(parser.parse_args(["--fake"]))
    kept = await harness.build(parser.parse_args(["--fake", "--app-budget"]))
    try:
        assert raised.engine.suggest_budget == harness.DEFAULT_TIMEOUT
        assert kept.engine.suggest_budget == SUGGEST_BUDGET and kept.engine.alt_budget == ALT_TIMEOUT
        assert kept.settings["app_budget"] is True and raised.settings["app_budget"] is False
    finally:
        await raised.close()
        await kept.close()
