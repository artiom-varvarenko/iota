"""Collect every headline number from the saved result files into one machine-readable `results.json`.

    uv run python eval/collect_results.py           # writes results.json at the repo root
    uv run python eval/collect_results.py --check   # exit 1 if results.json differs from the source files

Each entry names its source file (under models/ or eval/results/) and the field it was read from, so any
number can be checked by opening that file. Nothing is measured here and nothing is typed in by hand: the
values are read and rounded. `tests/test_results_json.py` fails when results.json and the sources disagree.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results.json"

SENT_SCORES = "models/initials-expand/scores.json"
BTN_SCORES = "models/quick-replies/scores.json"
SENT_CHECK = "eval/results/check_4b-q6k-lora-vulkan_greedy-grammar.json"
SENT_APP = "eval/results/local_score_4b-q6k-lora-vulkan_final.json"
KEYS = "eval/results/keypress_sim_4b-q6k-lora-vulkan_final.json"
BTN_LAPTOP = "eval/results/buttons_qr-0.8b-tuned-vulkan.json"
BTN_RULES = "eval/results/buttons_rules.json"
BTN_UNTUNED_4B = "eval/results/buttons_qwen3.5-4b.json"
SPEED = "eval/results/speed_bench_4b-q6k-lora-vulkan.json"
LEAK_SENT = "eval/results/leakage_initials-expand.json"
LEAK_BTN = "eval/results/leakage_quick-replies.json"


@dataclass(frozen=True)
class Spec:
    id: str
    criterion: str  # "lift", "usefulness" or "leakage"
    wording: str
    unit: str  # "percent", "points" (percentage points), "seconds", "presses", "characters", "rows"
    source: str
    field: str  # where in the source the value comes from, for a human reader
    read: Callable[[Any], tuple[float | int, str | None]]  # -> (value, "n of m" or None)
    headline: bool = False  # also stated in the README summary and docs/EVALUATION.md


def pct(n: int, d: int) -> tuple[float, str]:
    return round(100 * n / d, 1), f"{n} of {d}"


def student(name: str, key: str, epochs: int | None = None) -> Callable[[Any], tuple[float, None]]:
    def read(data: Any) -> tuple[float, None]:
        for s in data["students"]:
            if s["model"] == name and (epochs is None or s["epochs"] == epochs):
                return float(s[key]), None
        raise KeyError(f"no student {name} with {epochs} epochs")

    return read


def lift(name: str, epochs: int | None = None) -> Callable[[Any], tuple[float, None]]:
    def read(data: Any) -> tuple[float, None]:
        tuned, _ = student(name, "tuned", epochs)(data)
        untouched, _ = student(name, "untouched", epochs)(data)
        return round(tuned - untouched, 1), None

    return read


def table(name_start: str) -> Callable[[Any], tuple[float, str]]:
    def read(data: Any) -> tuple[float, str]:
        t = next(t for t in data["tables"] if t["name"].startswith(name_start))
        return pct(t["exact"], t["rows"])

    return read


def summary(group: str, name: str, key: str, scale: float = 1.0, digits: int = 1) -> Callable:
    def read(data: Any) -> tuple[float, str | None]:
        node = data["summary"]["overall"] if group == "overall" else data["summary"][group][name]
        value = node[key] * scale
        count = None
        if scale == 100 and key in ("exact1", "exact3", "first_look"):
            count = f"{round(node[key] * node['rows'])} of {node['rows']}"
        return round(value, digits), count

    return read


def field(*path: str | int, digits: int | None = None) -> Callable[[Any], tuple[float | int, None]]:
    def read(data: Any) -> tuple[float | int, None]:
        for p in path:
            data = data[p]
        return (round(data, digits) if digits is not None else data), None

    return read


SPECS: list[Spec] = [
    # Lift, sentences, on the distil labs platform (198 reviewed rows, exact sentence on the first guess).
    Spec(
        "sentences.platform.qwen3.5-4b.untouched",
        "lift",
        "Sentences, untouched Qwen3.5-4B, exact on the first guess (platform)",
        "percent",
        SENT_SCORES,
        "students[Qwen3.5-4B].untouched",
        student("Qwen3.5-4B", "untouched"),
        headline=True,
    ),
    Spec(
        "sentences.platform.qwen3.5-4b.tuned",
        "lift",
        "Sentences, tuned Qwen3.5-4B (the app's model), exact on the first guess (platform)",
        "percent",
        SENT_SCORES,
        "students[Qwen3.5-4B].tuned",
        student("Qwen3.5-4B", "tuned"),
        headline=True,
    ),
    Spec(
        "sentences.platform.qwen3.5-2b.untouched",
        "lift",
        "Sentences, untouched Qwen3.5-2B (platform)",
        "percent",
        SENT_SCORES,
        "students[Qwen3.5-2B].untouched",
        student("Qwen3.5-2B", "untouched"),
    ),
    Spec(
        "sentences.platform.qwen3.5-2b.tuned",
        "lift",
        "Sentences, tuned Qwen3.5-2B (platform)",
        "percent",
        SENT_SCORES,
        "students[Qwen3.5-2B].tuned",
        student("Qwen3.5-2B", "tuned"),
    ),
    Spec(
        "sentences.platform.qwen3.5-0.8b.untouched",
        "lift",
        "Sentences, untouched Qwen3.5-0.8B (platform)",
        "percent",
        SENT_SCORES,
        "students[Qwen3.5-0.8B].untouched",
        student("Qwen3.5-0.8B", "untouched"),
    ),
    Spec(
        "sentences.platform.qwen3.5-0.8b.tuned",
        "lift",
        "Sentences, tuned Qwen3.5-0.8B (platform)",
        "percent",
        SENT_SCORES,
        "students[Qwen3.5-0.8B].tuned",
        student("Qwen3.5-0.8B", "tuned"),
    ),
    Spec(
        "sentences.platform.teacher.run1",
        "lift",
        "Sentences, teacher zai.glm-5.3-low-thinking, run 1",
        "percent",
        SENT_SCORES,
        "references[0].runs[0]",
        field("references", 0, "runs", 0),
    ),
    Spec(
        "sentences.platform.teacher.run2",
        "lift",
        "Sentences, teacher zai.glm-5.3-low-thinking, run 2",
        "percent",
        SENT_SCORES,
        "references[0].runs[1]",
        field("references", 0, "runs", 1),
    ),
    Spec(
        "sentences.platform.gemini-3.8-flash",
        "lift",
        "Sentences, Gemini 3.8 Flash (platform)",
        "percent",
        SENT_SCORES,
        "references[1].score",
        field("references", 1, "score"),
    ),
    Spec(
        "sentences.platform.qwen3.5-4b.lift",
        "lift",
        "Sentences, tuned minus untouched Qwen3.5-4B (platform)",
        "points",
        SENT_SCORES,
        "students[Qwen3.5-4B].tuned - .untouched",
        lift("Qwen3.5-4B"),
    ),
    # Lift, sentences, on this laptop.
    Spec(
        "sentences.laptop.qwen3.5-4b.tuned.greedy",
        "lift",
        "Sentences, tuned 4B on the laptop GPU "
        "(llama.cpp, Q6_K base + LoRA), greedy with the app's grammar, exact",
        "percent",
        SENT_CHECK,
        "summary.exact_vs_reference / summary.rows",
        lambda d: pct(d["summary"]["exact_vs_reference"], d["summary"]["rows"]),
        headline=True,
    ),
    Spec(
        "sentences.laptop.platform-predictions",
        "lift",
        "Sentences, the platform's own predictions of the "
        "tuned 4B on the same rows, scored by the same script (cross-check of the platform score)",
        "percent",
        SENT_CHECK,
        "summary.platform_exact_vs_reference / summary.platform_rows",
        lambda d: pct(d["summary"]["platform_exact_vs_reference"], d["summary"]["platform_rows"]),
    ),
    Spec(
        "sentences.laptop.qwen3.5-4b.tuned.app.exact1",
        "lift",
        "Sentences, tuned 4B through the app's suggestion engine, exact first suggestion",
        "percent",
        SENT_APP,
        "summary.overall.exact1",
        summary("overall", "", "exact1", 100),
    ),
    Spec(
        "sentences.laptop.qwen3.5-4b.tuned.app.exact3",
        "usefulness",
        "Sentences, tuned 4B through the app's suggestion engine, exact sentence among the three shown",
        "percent",
        SENT_APP,
        "summary.overall.exact3",
        summary("overall", "", "exact3", 100),
        headline=True,
    ),
    # Lift, answer buttons, on the platform (346 reviewed rows, exact JSON answer).
    Spec(
        "buttons.platform.qwen3.5-0.8b.untouched",
        "lift",
        "Answer buttons, untouched Qwen3.5-0.8B, exact JSON answer (platform)",
        "percent",
        BTN_SCORES,
        "students[Qwen3.5-0.8B, 3 epochs].untouched",
        student("Qwen3.5-0.8B", "untouched", 3),
        headline=True,
    ),
    Spec(
        "buttons.platform.qwen3.5-0.8b.tuned",
        "lift",
        "Answer buttons, tuned Qwen3.5-0.8B, 3 epochs (the app's model), exact JSON answer (platform)",
        "percent",
        BTN_SCORES,
        "students[Qwen3.5-0.8B, 3 epochs].tuned",
        student("Qwen3.5-0.8B", "tuned", 3),
        headline=True,
    ),
    Spec(
        "buttons.platform.qwen3.5-0.8b.lift",
        "lift",
        "Answer buttons, tuned minus untouched Qwen3.5-0.8B, 3 epochs (platform)",
        "points",
        BTN_SCORES,
        "students[Qwen3.5-0.8B, 3 epochs].tuned - .untouched",
        lift("Qwen3.5-0.8B", 3),
    ),
    Spec(
        "buttons.platform.qwen3.5-0.8b-e5.tuned",
        "lift",
        "Answer buttons, tuned Qwen3.5-0.8B, 5 epochs (platform)",
        "percent",
        BTN_SCORES,
        "students[Qwen3.5-0.8B, 5 epochs].tuned",
        student("Qwen3.5-0.8B", "tuned", 5),
    ),
    Spec(
        "buttons.platform.qwen3.5-2b.untouched",
        "lift",
        "Answer buttons, untouched Qwen3.5-2B (platform)",
        "percent",
        BTN_SCORES,
        "students[Qwen3.5-2B].untouched",
        student("Qwen3.5-2B", "untouched"),
    ),
    Spec(
        "buttons.platform.qwen3.5-2b.tuned",
        "lift",
        "Answer buttons, tuned Qwen3.5-2B (platform)",
        "percent",
        BTN_SCORES,
        "students[Qwen3.5-2B].tuned",
        student("Qwen3.5-2B", "tuned"),
    ),
    Spec(
        "buttons.platform.teacher",
        "lift",
        "Answer buttons, teacher zai.glm-5.3-low-thinking (two runs)",
        "percent",
        BTN_SCORES,
        "references[0].score",
        field("references", 0, "score"),
    ),
    Spec(
        "buttons.platform.gemini-3.8-flash",
        "lift",
        "Answer buttons, Gemini 3.8 Flash (platform)",
        "percent",
        BTN_SCORES,
        "references[1].score",
        field("references", 1, "score"),
    ),
    # Lift, answer buttons, on this laptop.
    Spec(
        "buttons.laptop.qwen3.5-0.8b.tuned",
        "lift",
        "Answer buttons, tuned 0.8B on the laptop GPU (llama.cpp, JSON mode), model alone, exact",
        "percent",
        BTN_LAPTOP,
        "tables[tuned Qwen3.5-0.8B].exact",
        table("tuned Qwen3.5-0.8B"),
        headline=True,
    ),
    Spec(
        "buttons.laptop.qwen3.5-0.8b.tuned.with-rules",
        "lift",
        "Answer buttons, tuned 0.8B with the built-in "
        "rules for its unusable answers (what the app does), exact",
        "percent",
        BTN_LAPTOP,
        "tables[tuned 0.8B, rules where unusable].exact",
        table("tuned 0.8B, rules"),
    ),
    Spec(
        "buttons.laptop.rules",
        "lift",
        "Answer buttons, the built-in rules alone (no model, current code), exact; the rules "
        "were corrected after reading their mistakes on this test set, so this is optimistic",
        "percent",
        BTN_RULES,
        "tables[built-in rules].exact",
        table("built-in rules"),
    ),
    Spec(
        "buttons.laptop.qwen3.5-4b-untouched",
        "lift",
        "Answer buttons, untouched qwen3.5:4b (a larger base, served by Ollama), model alone, exact",
        "percent",
        BTN_UNTUNED_4B,
        "tables[qwen3.5:4b (untuned, JSON mode)].exact",
        table("qwen3.5:4b (untuned"),
    ),
    # Usefulness: key presses, from the simulated careful user, tuned 4B with the app's settings.
    Spec(
        "keys.presses_per_sentence",
        "usefulness",
        "Key presses and taps per sentence, simulated careful user, tuned 4B",
        "presses",
        KEYS,
        "summary.overall.presses_per_sentence",
        summary("overall", "", "presses_per_sentence"),
    ),
    Spec(
        "keys.full_chars_per_sentence",
        "usefulness",
        "Characters to type the same sentences in full, spaces included",
        "characters",
        KEYS,
        "summary.overall.full_chars_per_sentence",
        summary("overall", "", "full_chars_per_sentence"),
    ),
    Spec(
        "keys.saved",
        "usefulness",
        "Key presses saved against typing in full",
        "percent",
        KEYS,
        "summary.overall.saved",
        summary("overall", "", "saved", 100),
        headline=True,
    ),
    Spec(
        "keys.first_look",
        "usefulness",
        "Sentences right among the three suggestions after the letters alone",
        "percent",
        KEYS,
        "summary.overall.first_look",
        summary("overall", "", "first_look", 100),
    ),
    Spec(
        "keys.corrected",
        "usefulness",
        "Sentences reached by tapping a wrong word and picking another",
        "percent",
        KEYS,
        "summary.overall.corrected",
        summary("overall", "", "corrected", 100),
    ),
    Spec(
        "keys.typed_in_full",
        "usefulness",
        "Sentences the user had to type in full",
        "percent",
        KEYS,
        "summary.overall.typed_in_full",
        summary("overall", "", "typed_in_full", 100),
    ),
    Spec(
        "keys.other_spoke_first.saved",
        "usefulness",
        "Key presses saved when the other person spoke first",
        "percent",
        KEYS,
        "summary.heard.other spoke first.saved",
        summary("heard", "other spoke first", "saved", 100),
    ),
    # Usefulness: measured model delays on the laptop GPU.
    Spec(
        "speed.suggestion_round",
        "usefulness",
        "One round of suggestions as the app asks (greedy request plus one request with n = 6), median of 24",
        "seconds",
        SPEED,
        "greedy+n6.median_s",
        field("greedy+n6", "median_s"),
    ),
    Spec(
        "speed.suggestion_round.separate",
        "usefulness",
        "The same round as seven separate requests (the old way), median of 24",
        "seconds",
        SPEED,
        "separate.median_s",
        field("separate", "median_s"),
    ),
    Spec(
        "speed.alternatives",
        "usefulness",
        "Word alternatives, one request with n = 8, median of 24",
        "seconds",
        SPEED,
        "alt-n8.median_s",
        field("alt-n8", "median_s"),
    ),
    Spec(
        "speed.buttons",
        "usefulness",
        "Answer buttons, tuned 0.8B, one request, median over the 346 rows",
        "seconds",
        BTN_LAPTOP,
        "median_seconds",
        field("median_seconds", digits=3),
    ),
    # Leakage between training and test data.
    Spec(
        "leakage.sentences.test_answers_in_train",
        "leakage",
        "Sentence test rows whose answer is also a training answer",
        "rows",
        LEAK_SENT,
        "test_answers_in_train",
        field("test_answers_in_train"),
    ),
    Spec(
        "leakage.sentences.test_inputs_in_train",
        "leakage",
        "Sentence test rows whose input (Heard and Typed) "
        "also occurs in training, always with a different answer",
        "rows",
        LEAK_SENT,
        "test_inputs_in_train",
        field("test_inputs_in_train"),
    ),
    Spec(
        "leakage.sentences.test_pairs_in_train",
        "leakage",
        "Sentence test rows whose input and answer both occur together in training",
        "rows",
        LEAK_SENT,
        "test_pairs_in_train",
        field("test_pairs_in_train"),
    ),
    Spec(
        "leakage.buttons.test_inputs_in_train",
        "leakage",
        "Answer-button test rows whose Heard line also occurs in training",
        "rows",
        LEAK_BTN,
        "test_inputs_in_train",
        field("test_inputs_in_train"),
    ),
]


def collect(root: Path = ROOT) -> dict[str, Any]:
    cache: dict[str, Any] = {}
    results = []
    for spec in SPECS:
        if spec.source not in cache:
            cache[spec.source] = json.loads((root / spec.source).read_text(encoding="utf-8"))
        value, count = spec.read(cache[spec.source])
        entry: dict[str, Any] = {
            "id": spec.id,
            "criterion": spec.criterion,
            "value": value,
            "unit": spec.unit,
            "wording": spec.wording,
            "source": spec.source,
            "field": spec.field,
        }
        if count:
            entry["count"] = count
        if spec.headline:
            entry["headline"] = True
        results.append(entry)
    return {
        "about": "Every headline number of this project, read from the file named in `source` by "
        "eval/collect_results.py. Regenerate with `uv run python eval/collect_results.py`; "
        "tests/test_results_json.py fails when this file and the sources disagree.",
        "results": results,
    }


def render(data: dict[str, Any]) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--check", action="store_true", help="compare with results.json instead of writing")
    args = parser.parse_args(argv)
    text = render(collect())
    if args.check:
        same = OUT.is_file() and OUT.read_text(encoding="utf-8") == text
        sys.stdout.write("results.json matches the sources\n" if same else "results.json is out of date\n")
        return 0 if same else 1
    OUT.write_text(text, encoding="utf-8")
    sys.stdout.write(f"wrote {OUT.relative_to(ROOT)} with {len(SPECS)} numbers\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
