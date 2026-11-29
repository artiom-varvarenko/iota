"""results.json must agree with the result files it was collected from, and the docs with results.json."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "eval"))

import collect_results  # noqa: E402

RESULTS = json.loads((ROOT / "results.json").read_text(encoding="utf-8"))


def formatted(entry: dict) -> str:
    if entry["unit"] == "percent":
        return f"{entry['value']:.1f}%"
    if entry["unit"] == "points":
        return f"{entry['value']:.1f} points"
    return str(entry["value"])


def test_results_json_matches_the_source_files() -> None:
    assert RESULTS == collect_results.collect(), "run: uv run python eval/collect_results.py"


def test_every_number_comes_from_a_file_in_the_repo() -> None:
    for entry in RESULTS["results"]:
        assert entry["source"].startswith(("models/", "eval/results/")), entry["id"]
        assert (ROOT / entry["source"]).is_file(), entry["source"]
        if "also_source" in entry:
            assert entry["also_source"].startswith(("models/", "eval/results/")), entry["id"]
            assert (ROOT / entry["also_source"]).is_file(), entry["also_source"]
        assert entry["unit"] and entry["wording"] and entry["field"], entry["id"]


def test_ids_are_unique() -> None:
    ids = [e["id"] for e in RESULTS["results"]]
    assert len(ids) == len(set(ids))


def test_headline_numbers_are_stated_in_the_readme_and_the_evaluation_guide() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    guide = (ROOT / "docs" / "EVALUATION.md").read_text(encoding="utf-8")
    headline = [e for e in RESULTS["results"] if e.get("headline")]
    assert len(headline) >= 6
    for entry in headline:
        assert formatted(entry) in readme, (entry["id"], formatted(entry))
        assert formatted(entry) in guide, (entry["id"], formatted(entry))


def test_the_laptop_sentence_score_can_be_recounted_from_its_rows() -> None:
    data = json.loads((ROOT / collect_results.SENT_CHECK).read_text(encoding="utf-8"))
    rows = data["rows"]
    assert len(rows) == data["summary"]["rows"] == 198
    assert sum(r["local"] == r["reference"] for r in rows) == data["summary"]["exact_vs_reference"]
    assert (
        sum(r["platform"] == r["reference"] for r in rows) == data["summary"]["platform_exact_vs_reference"]
    )


def test_the_laptop_rows_are_the_published_test_set() -> None:
    data = json.loads((ROOT / collect_results.SENT_CHECK).read_text(encoding="utf-8"))
    test = [
        json.loads(line) for line in (ROOT / "models/initials-expand/test.jsonl").read_text().splitlines()
    ]
    references = [next(m["content"] for m in r["messages"] if m["role"] == "assistant") for r in test]
    assert [r["reference"] for r in data["rows"]] == references


def _exact(got, want: dict) -> bool:
    return got is not None and got.kind == want["kind"] and got.options == want["options"]


def test_the_laptop_button_scores_can_be_recounted_from_the_saved_answers() -> None:
    from oneletter.engine import parse_buttons, rule_buttons  # noqa: PLC0415

    data = json.loads((ROOT / collect_results.BTN_LAPTOP).read_text(encoding="utf-8"))
    rows = data["rows_detail"]
    tables = {t["name"]: t for t in data["tables"]}
    alone = sum(_exact(parse_buttons(r["raw"]), r["want"]) for r in rows)
    with_rules = sum(_exact(parse_buttons(r["raw"]) or rule_buttons(r["heard"]), r["want"]) for r in rows)
    assert len(rows) == 346
    assert alone == tables["tuned Qwen3.5-0.8B, fae7eb3c (llama.cpp Vulkan, JSON mode)"]["exact"] == 327
    assert with_rules == tables["tuned 0.8B, rules where unusable (what the app does)"]["exact"] == 328


def test_the_rules_file_matches_the_rules_in_the_code() -> None:
    from oneletter.engine import load_rows, rule_buttons  # noqa: PLC0415

    data = json.loads((ROOT / collect_results.BTN_RULES).read_text(encoding="utf-8"))
    rows = load_rows(str(ROOT / "models/quick-replies/test.jsonl"))
    exact = sum(_exact(rule_buttons(h), w.__dict__) for h, w in rows)
    assert exact == data["tables"][0]["exact"], "run: uv run python eval/buttons_score.py"


def test_the_keypress_split_and_the_suggestion_counts_recount_from_the_saved_rows() -> None:
    keys = json.loads((ROOT / collect_results.KEYS).read_text(encoding="utf-8"))
    corrected = [r for r in keys["rows"] if r["outcome"] == "corrected"]
    typed = [r for r in corrected if any(s["action"] == "type_word" for s in r["steps"])]
    assert (len(corrected), len(corrected) - len(typed), len(typed)) == (76, 35, 41)
    app = json.loads((ROOT / collect_results.SENT_APP).read_text(encoding="utf-8"))
    shown = [len(r["suggestions"]) for r in app["rows"]]
    assert [shown.count(k) for k in (1, 2, 3)] == [96, 39, 63]
    assert sum(r["seconds"] > 1.5 for r in app["rows"]) == 66


def test_the_hub_timings_can_be_recounted_from_their_values() -> None:
    import statistics

    data = json.loads((ROOT / collect_results.HUB_TIMING).read_text(encoding="utf-8"))
    hub = {e["id"]: e for e in RESULTS["results"] if e["id"].startswith("hub.")}
    assert len(hub) == 2 * len(collect_results.HUB_KEYS)
    for part, key, _wording in collect_results.HUB_KEYS:
        values = data[part]["timing"][key]["values_ms"]
        name = key.removesuffix("_ms")
        assert hub[f"hub.{name}.median"]["value"] == statistics.median(values), key
        assert hub[f"hub.{name}.slowest"]["value"] == max(values), key
        assert hub[f"hub.{name}.median"]["count"] == f"{len(values)} values", key


def test_the_untouched_baselines_and_the_hearing_check_recount_from_their_rows() -> None:
    test = [
        json.loads(line) for line in (ROOT / "models/initials-expand/test.jsonl").read_text().splitlines()
    ]
    references = [next(m["content"] for m in r["messages"] if m["role"] == "assistant") for r in test]
    files = (
        collect_results.BASE_NO_GRAMMAR,
        collect_results.BASE_GRAMMAR,
        collect_results.BASE_FEWSHOT,
        collect_results.BASE_FEWSHOT2,
        collect_results.TUNED_APP,
        collect_results.TUNED_NOTHING,
    )
    for name in files:
        data = json.loads((ROOT / name).read_text(encoding="utf-8"))
        rows, summary = data["rows"], data["summary"]
        assert [r["reference"] for r in rows] == references, name
        assert sum(r["answer"] == r["reference"] for r in rows) == summary["exact"], name
        heard = [r for r in rows if r["heard_in_test"] != "(nothing)"]
        assert len(heard) == summary["rows_with_heard"] == 137, name
        assert sum(r["answer"] == r["reference"] for r in heard) == summary["exact_rows_with_heard"], name
    adapter_off = files[:4]
    for name in adapter_off:
        assert json.loads((ROOT / name).read_text(encoding="utf-8"))["setup"]["lora_scale"] == 0, name
    nothing = json.loads((ROOT / collect_results.TUNED_NOTHING).read_text(encoding="utf-8"))
    assert all(r["user"].startswith("Heard: (nothing)\n") for r in nothing["rows"])


def test_the_few_shot_examples_are_training_rows_not_test_rows() -> None:
    test = [
        json.loads(line) for line in (ROOT / "models/initials-expand/test.jsonl").read_text().splitlines()
    ]
    test_answers = {next(m["content"] for m in r["messages"] if m["role"] == "assistant") for r in test}
    test_inputs = {next(m["content"] for m in r["messages"] if m["role"] == "user") for r in test}
    for name in ("eval/fewshot_initials-expand.json", "eval/fewshot_initials-expand_set2.json"):
        shots = json.loads((ROOT / name).read_text(encoding="utf-8"))["examples"]
        assert 3 <= len(shots) <= 5, name
        for shot in shots:
            assert shot["answer"] not in test_answers and shot["user"] not in test_inputs, shot


def test_the_context_pairs_recount_and_their_letters_come_from_the_sentences() -> None:
    pairs = [
        json.loads(line)
        for line in (ROOT / "models/initials-expand/context_pairs.jsonl").read_text().splitlines()
        if line.strip()
    ]
    assert len(pairs) == 30
    for p in pairs:
        for side in ("a", "b"):
            assert " ".join(w[0] for w in p[side]["want"].split()) == p["typed"], p
        assert p["a"]["want"] != p["b"]["want"] and p["a"]["heard"] != p["b"]["heard"], p
    for name in (collect_results.PAIRS_TUNED, collect_results.PAIRS_UNTOUCHED):
        data = json.loads((ROOT / name).read_text(encoding="utf-8"))
        right = [
            (r["a"]["answer"] == r["a"]["want"]) + (r["b"]["answer"] == r["b"]["want"]) for r in data["pairs"]
        ]
        s = data["summary"]
        assert (right.count(2), right.count(1), right.count(0)) == (
            s["both right"],
            s["one right"],
            s["neither"],
        )
        assert sum(right) == s["sentences_right"]
        assert [r["typed"] for r in data["pairs"]] == [p["typed"] for p in pairs], name


def test_the_look_counts_recount_from_the_saved_simulation_rows() -> None:
    keys = json.loads((ROOT / collect_results.KEYS).read_text(encoding="utf-8"))["rows"]
    words = json.loads((ROOT / collect_results.WORDCOMPLETE).read_text(encoding="utf-8"))["rows"]
    looks = json.loads((ROOT / collect_results.LOOKS).read_text(encoding="utf-8"))["overall"]
    one_letter = sum(1 + sum(s["action"] == "correct" for s in r["steps"]) for r in keys) / len(keys)
    per_word = sum(r["tapped_words"] + r["typed_words"] for r in words) / len(words)
    assert looks["one_letter_looks_per_sentence"] == round(one_letter, 2)
    assert looks["word_completion_looks_per_sentence"] == round(per_word, 2)
    assert per_word == sum(len(r["reference"].split()) for r in words) / len(words)
