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
SENT_EXPORT = "models/initials-expand/platform/metrics.json"
BTN_EXPORT = "models/quick-replies/platform/metrics.json"
SENT_DATA = "models/initials-expand/data_provenance.json"
WORDCOMPLETE = "eval/results/wordcomplete_baseline.json"
SENT_CHECK = "eval/results/check_4b-q6k-lora-vulkan_greedy-grammar.json"
SENT_APP = "eval/results/local_score_4b-q6k-lora-vulkan_final.json"
KEYS = "eval/results/keypress_sim_4b-q6k-lora-vulkan_final.json"
BTN_LAPTOP = "eval/results/buttons_qr-0.8b-tuned-vulkan.json"
BTN_RULES = "eval/results/buttons_rules.json"
BTN_UNTUNED_4B = "eval/results/buttons_qwen3.5-4b.json"
SPEED = "eval/results/speed_bench_4b-q6k-lora-vulkan.json"
LEAK_SENT = "eval/results/leakage_initials-expand.json"
LEAK_BTN = "eval/results/leakage_quick-replies.json"
HUB_TIMING = "eval/results/hub_timing_4b-q6k-lora-vulkan_2026-11-29.json"
# One server, the adapter switched off per request (eval/sentence_baselines.py, eval/buttons_score.py).
BASE_NO_GRAMMAR = "eval/results/sentences_4b-untouched-vulkan_no-grammar.json"
BASE_GRAMMAR = "eval/results/sentences_4b-untouched-vulkan_app-grammar.json"
BASE_FEWSHOT = "eval/results/sentences_4b-untouched-vulkan_app-grammar_fewshot4.json"
BASE_FEWSHOT2 = "eval/results/sentences_4b-untouched-vulkan_app-grammar_fewshot4-set2.json"
TUNED_APP = "eval/results/sentences_4b-tuned-vulkan_app-grammar.json"
TUNED_NOTHING = "eval/results/sentences_4b-tuned-vulkan_app-grammar_heard-nothing.json"
BTN_UNTOUCHED = "eval/results/buttons_qr-0.8b-untouched-vulkan.json"
PAIRS_TUNED = "eval/results/context_pairs_4b-tuned-vulkan.json"
PAIRS_UNTOUCHED = "eval/results/context_pairs_4b-untouched-vulkan.json"
LOOKS = "eval/results/looks_count.json"
BTN_SCALE = "eval/results/buttons_scale_qr-0.8b-tuned-vulkan.json"
PHRASE_DAY = "eval/results/phrase_day_saved.json"


@dataclass(frozen=True)
class Spec:
    id: str
    criterion: str  # "lift", "usefulness", "creativity" or "leakage"
    wording: str
    # "percent", "points" (percentage points), "seconds", "milliseconds", "presses", "characters", "rows",
    # "pairs", "sentences", "looks"
    unit: str
    source: str
    field: str  # where in the source the value comes from, for a human reader
    read: Callable[..., tuple[float | int, str | None]]  # -> (value, "n of m" or None)
    headline: bool = False  # also stated in the README summary and docs/EVALUATION.md
    also: str | None = None  # a second source file; `read` then gets both (a difference of two files)


def pct(n: int, d: int) -> tuple[float, str]:
    return round(100 * n / d, 1), f"{n} of {d}"


def student(name: str, key: str, epochs: int | None = None) -> Callable[[Any], tuple[float, None]]:
    def read(data: Any) -> tuple[float, None]:
        for s in data["students"]:
            if s["model"] == name and (epochs is None or s["epochs"] == epochs):
                return float(s[key]), None
        raise KeyError(f"no student {name} with {epochs} epochs")

    return read


SENT_ROWS, BTN_ROWS = 198, 346


def export(platform_id: str, which: str, rows: int) -> Callable[[Any], tuple[float, str]]:
    """A score from the platform's own export: `which` is "base" (untouched) or "tuned"."""

    def read(data: Any) -> tuple[float, str]:
        s = next(s for s in data["students"] if s["platform_id"] == platform_id)
        return pct(round(s[f"{which}_model_performance"]["binary"] * rows), rows)

    return read


def export_lift(platform_id: str) -> Callable[[Any], tuple[float, None]]:
    def read(data: Any) -> tuple[float, None]:
        s = next(s for s in data["students"] if s["platform_id"] == platform_id)
        tuned, base = s["tuned_model_performance"]["binary"], s["base_model_performance"]["binary"]
        return round(100 * (tuned - base), 1), None

    return read


def rows_without(file: str, key: str, group: str = "scores_without_near_answers") -> Callable:
    def read(data: Any) -> tuple[float, str]:
        node = data[group][file]
        return pct(node[f"{key}_without_near"], node["rows_without_near"])

    return read


def sentences(key: str = "exact", rows: str = "rows") -> Callable[[Any], tuple[float, str]]:
    """Exact share from an eval/sentence_baselines.py result: all rows, or (key, rows) of a subset."""

    def read(data: Any) -> tuple[float, str]:
        return pct(data["summary"][key], data["summary"][rows])

    return read


def sentences_gap(key: str = "exact", rows: str = "rows") -> Callable[[Any, Any], tuple[float, None]]:
    """Percentage points between two eval/sentence_baselines.py results (source minus also)."""

    def read(a: Any, b: Any) -> tuple[float, None]:
        sa, sb = a["summary"], b["summary"]
        return round(100 * sa[key] / sa[rows] - 100 * sb[key] / sb[rows], 1), None

    return read


def pairs_count(key: str) -> Callable[[Any], tuple[int, str]]:
    def read(data: Any) -> tuple[int, str]:
        return data["summary"][key], f"{data['summary'][key]} of {data['summary']['pairs']}"

    return read


def _exact(data: Any, name_start: str) -> int:
    return next(t for t in data["tables"] if t["name"].startswith(name_start))["exact"]


def table(name_start: str) -> Callable[[Any], tuple[float, str]]:
    def read(data: Any) -> tuple[float, str]:
        t = next(t for t in data["tables"] if t["name"].startswith(name_start))
        return pct(t["exact"], t["rows"])

    return read


# Shares of rows, so they can also be given as "n of m".
COUNTED = ("exact1", "exact3", "first_look", "corrected", "corrected_taps_only", "corrected_with_typed_word")


def summary(group: str, name: str, key: str, scale: float = 1.0, digits: int = 1) -> Callable:
    def read(data: Any) -> tuple[float, str | None]:
        node = data["summary"]["overall"] if group == "overall" else data["summary"][group][name]
        value = node[key] * scale
        count = None
        if scale == 100 and key in COUNTED:
            count = f"{round(node[key] * node['rows'])} of {node['rows']}"
        return round(value, digits), count

    return read


def field(*path: str | int, digits: int | None = None) -> Callable[[Any], tuple[float | int, None]]:
    def read(data: Any) -> tuple[float | int, None]:
        for p in path:
            data = data[p]
        return (round(data, digits) if digits is not None else data), None

    return read


def hub_timing(part: str, key: str, which: str) -> Callable[[Any], tuple[float | int, str]]:
    """The median or slowest value of one state.timing key, with how many values it was taken from."""

    def read(data: Any) -> tuple[float | int, str]:
        t = data[part]["timing"][key]
        return t[which], f"{t['count']} values"

    return read


# The hub's own end-to-end timings (tools/demo_drive.py --json): (part, key, wording).
HUB_KEYS = (
    (
        "conversation",
        "suggest_ms",
        "Last key press until three suggestions (includes the 80 ms typing pause), scripted conversation "
        "through the running hub, 10 runs",
    ),
    ("conversation", "alternatives_ms", "Tap on a word until alternatives, scripted conversation, 10 runs"),
    ("conversation", "buttons_ms", "Heard line until answer buttons, scripted conversation, 10 runs"),
    (
        "conversation",
        "speak_ms",
        "Choice until playback start with the audio prepared (silent play command), scripted conversation, "
        "10 runs",
    ),
    (
        "conversation",
        "glasses_ms",
        "Scene handed to the glasses driver until both arms acknowledged (G1, Glassly firmware, back-to-back "
        "steps), scripted conversation, 10 runs",
    ),
    (
        "listening",
        "heard_ms",
        "End of speech until answer buttons, listener fed a file of synthetic questions at real-time speed "
        "(0.5 s silence wait)",
    ),
)


def hub_specs() -> list[Spec]:
    out = []
    for part, key, wording in HUB_KEYS:
        name = key.removesuffix("_ms")
        for which, label in (("median_ms", "median"), ("slowest_ms", "slowest")):
            out.append(
                Spec(
                    f"hub.{name}.{label}",
                    "usefulness",
                    f"{wording}, {label}",
                    "milliseconds",
                    HUB_TIMING,
                    f"{part}.timing.{key}.{which}",
                    hub_timing(part, key, which),
                )
            )
    return out


SPECS: list[Spec] = [
    # Lift, sentences, on the distil labs platform (198 reviewed rows, exact sentence on the first guess).
    Spec(
        "sentences.platform.qwen3.5-4b.untouched",
        "lift",
        "Sentences, untouched Qwen3.5-4B, exact on the first guess (platform, no grammar; the platform "
        "publishes the score of the untouched model but not its per-row answers)",
        "percent",
        SENT_EXPORT,
        "students[6c3bc265].base_model_performance.binary",
        export("6c3bc265-bcce-4a2b-8a2d-05ba49f9de49", "base", SENT_ROWS),
        headline=True,
    ),
    Spec(
        "sentences.platform.qwen3.5-4b.tuned",
        "lift",
        "Sentences, tuned Qwen3.5-4B (the app's model), exact on the first guess (platform; per-row answers "
        "in models/initials-expand/platform/predictions_tuned-qwen3.5-4b_6c3bc265.jsonl)",
        "percent",
        SENT_EXPORT,
        "students[6c3bc265].tuned_model_performance.binary",
        export("6c3bc265-bcce-4a2b-8a2d-05ba49f9de49", "tuned", SENT_ROWS),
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
        "Sentences, tuned minus untouched Qwen3.5-4B (platform; the untouched model without the app's "
        "grammar, the tuned one too)",
        "points",
        SENT_EXPORT,
        "students[6c3bc265]: tuned binary - base binary",
        export_lift("6c3bc265-bcce-4a2b-8a2d-05ba49f9de49"),
    ),
    # Lift, sentences, on this laptop: three untouched baselines on the same server, adapter off per request.
    Spec(
        "sentences.laptop.qwen3.5-4b.untouched.no-grammar",
        "lift",
        "Sentences, untouched 4B on the laptop (same llama.cpp server, adapter switched off per request), "
        "contract prompt, no grammar, greedy, exact",
        "percent",
        BASE_NO_GRAMMAR,
        "summary.exact / summary.rows",
        sentences(),
    ),
    Spec(
        "sentences.laptop.qwen3.5-4b.untouched.grammar",
        "lift",
        "Sentences, untouched 4B on the laptop with the app's grammar and system prompt (adapter off per "
        "request), greedy, exact",
        "percent",
        BASE_GRAMMAR,
        "summary.exact / summary.rows",
        sentences(),
        headline=True,
    ),
    Spec(
        "sentences.laptop.qwen3.5-4b.untouched.grammar.fewshot",
        "lift",
        "Sentences, untouched 4B with the app's grammar, thinking off and four worked examples from the "
        "training file in the prompt (eval/fewshot_initials-expand.json), greedy, exact",
        "percent",
        BASE_FEWSHOT,
        "summary.exact / summary.rows",
        sentences(),
        headline=True,
    ),
    Spec(
        "sentences.laptop.qwen3.5-4b.untouched.grammar.fewshot.set2",
        "lift",
        "Sentences, the same few-shot baseline with a second set of four training examples "
        "(eval/fewshot_initials-expand_set2.json), exact",
        "percent",
        BASE_FEWSHOT2,
        "summary.exact / summary.rows",
        sentences(),
    ),
    Spec(
        "sentences.laptop.qwen3.5-4b.tuned.same-script",
        "lift",
        "Sentences, tuned 4B scored by the same script as the untouched baselines "
        "(eval/sentence_baselines.py, app grammar, greedy), exact",
        "percent",
        TUNED_APP,
        "summary.exact / summary.rows",
        sentences(),
    ),
    Spec(
        "sentences.laptop.qwen3.5-4b.lift.over-grammar",
        "lift",
        "Sentences, tuned minus untouched 4B, both with the app's grammar on the laptop",
        "points",
        TUNED_APP,
        "summary: tuned exact % - untouched exact %",
        sentences_gap(),
        also=BASE_GRAMMAR,
    ),
    Spec(
        "sentences.laptop.qwen3.5-4b.lift.over-fewshot",
        "lift",
        "Sentences, tuned minus the stronger untouched baseline (grammar and four worked examples)",
        "points",
        TUNED_APP,
        "summary: tuned exact % - few-shot untouched exact %",
        sentences_gap(),
        also=BASE_FEWSHOT,
    ),
    # Creativity: what hearing the other person is worth (tuned 4B, heard line kept or replaced by (nothing)).
    Spec(
        "sentences.laptop.qwen3.5-4b.tuned.heard-rows",
        "creativity",
        "Sentences, tuned 4B, the 137 rows where the other person said something, with the heard line, exact",
        "percent",
        TUNED_APP,
        "summary.exact_rows_with_heard / summary.rows_with_heard",
        sentences("exact_rows_with_heard", "rows_with_heard"),
    ),
    Spec(
        "sentences.laptop.qwen3.5-4b.tuned.heard-rows.heard-removed",
        "creativity",
        "Sentences, tuned 4B, the same 137 rows with the heard line replaced by (nothing), exact",
        "percent",
        TUNED_NOTHING,
        "summary.exact_rows_with_heard / summary.rows_with_heard",
        sentences("exact_rows_with_heard", "rows_with_heard"),
    ),
    Spec(
        "sentences.laptop.qwen3.5-4b.tuned.heard-removed",
        "creativity",
        "Sentences, tuned 4B, all 198 rows with every heard line replaced by (nothing), exact",
        "percent",
        TUNED_NOTHING,
        "summary.exact / summary.rows",
        sentences(),
    ),
    Spec(
        "sentences.laptop.qwen3.5-4b.tuned.hearing-worth",
        "creativity",
        "Sentences, tuned 4B, rows where something was heard: exact with the heard line minus exact "
        "without it",
        "points",
        TUNED_APP,
        "summary: exact % on heard rows - the same with (nothing)",
        sentences_gap("exact_rows_with_heard", "rows_with_heard"),
        also=TUNED_NOTHING,
    ),
    Spec(
        "pairs.tuned.both-right",
        "creativity",
        "Same letters after two different heard lines (30 pairs written by an AI agent for this check): "
        "tuned 4B exact on both sides",
        "pairs",
        PAIRS_TUNED,
        "summary['both right']",
        pairs_count("both right"),
    ),
    Spec(
        "pairs.tuned.one-right",
        "creativity",
        "Same letters, two heard lines: tuned 4B exact on one side only",
        "pairs",
        PAIRS_TUNED,
        "summary['one right']",
        pairs_count("one right"),
    ),
    Spec(
        "pairs.tuned.neither",
        "creativity",
        "Same letters, two heard lines: tuned 4B exact on neither side",
        "pairs",
        PAIRS_TUNED,
        "summary.neither",
        pairs_count("neither"),
    ),
    Spec(
        "pairs.tuned.sentences-right",
        "creativity",
        "Same letters, two heard lines: wanted sentences the tuned 4B wrote exactly (of 60)",
        "sentences",
        PAIRS_TUNED,
        "summary.sentences_right",
        field("summary", "sentences_right"),
    ),
    Spec(
        "pairs.untouched.both-right",
        "creativity",
        "Same letters, two heard lines: untouched 4B (app grammar) exact on both sides",
        "pairs",
        PAIRS_UNTOUCHED,
        "summary['both right']",
        pairs_count("both right"),
    ),
    Spec(
        "pairs.untouched.sentences-right",
        "creativity",
        "Same letters, two heard lines: wanted sentences the untouched 4B wrote exactly (of 60)",
        "sentences",
        PAIRS_UNTOUCHED,
        "summary.sentences_right",
        field("summary", "sentences_right"),
    ),
    Spec(
        "leakage.pairs.wanted_in_train",
        "leakage",
        "Wanted sentences of the 30 pairs that occur as a training answer",
        "sentences",
        PAIRS_TUNED,
        "leakage.in_train_answers_exactly",
        field("leakage", "in_train_answers_exactly"),
    ),
    Spec(
        "leakage.pairs.wanted_near_train",
        "leakage",
        "Wanted sentences of the 30 pairs within one word of a training answer (short sentences often are)",
        "sentences",
        PAIRS_TUNED,
        "leakage.within_one_word_of_a_train_answer",
        field("leakage", "within_one_word_of_a_train_answer"),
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
        "Sentences, tuned 4B through the app's suggestion engine, exact first suggestion (what the app shows "
        "first; time limits raised to 20 s)",
        "percent",
        SENT_APP,
        "summary.overall.exact1",
        summary("overall", "", "exact1", 100),
        headline=True,
    ),
    Spec(
        "sentences.laptop.qwen3.5-4b.tuned.app.exact3",
        "usefulness",
        "Sentences, tuned 4B through the app's suggestion engine, exact sentence among the suggestions shown "
        "(up to three; time limits raised to 20 s, so an upper bound for the app's 1.5 s limit)",
        "percent",
        SENT_APP,
        "summary.overall.exact3",
        summary("overall", "", "exact3", 100),
        headline=True,
    ),
    Spec(
        "sentences.laptop.app.rows_with_one_suggestion",
        "usefulness",
        "Rows where the engine showed only one suggestion (the samples agreed, even after the fill request)",
        "rows",
        SENT_APP,
        "summary.overall.shown.1",
        field("summary", "overall", "shown", "1"),
    ),
    Spec(
        "sentences.laptop.app.rows_with_two_suggestions",
        "usefulness",
        "Rows where the engine showed two suggestions",
        "rows",
        SENT_APP,
        "summary.overall.shown.2",
        field("summary", "overall", "shown", "2"),
    ),
    Spec(
        "sentences.laptop.app.rows_with_three_suggestions",
        "usefulness",
        "Rows where the engine showed three suggestions",
        "rows",
        SENT_APP,
        "summary.overall.shown.3",
        field("summary", "overall", "shown", "3"),
    ),
    Spec(
        "sentences.laptop.app.rows_over_app_budget",
        "usefulness",
        "Rows whose whole round (with the fill request) took longer than the app's limit of 1.5 s",
        "rows",
        SENT_APP,
        "summary.overall.rows_over_app_budget",
        field("summary", "overall", "rows_over_app_budget"),
    ),
    Spec(
        "sentences.laptop.app.exact3_hits_below_first_in_slow_rows",
        "usefulness",
        "Exact@3 hits in the second or third place of a row that took longer than 1.5 s (the app might "
        "not have shown them in time)",
        "rows",
        SENT_APP,
        "summary.overall.exact3_hits_below_first_in_rows_over_app_budget",
        field("summary", "overall", "exact3_hits_below_first_in_rows_over_app_budget"),
    ),
    Spec(
        "sentences.laptop.median_first_list_seconds",
        "usefulness",
        "Median time to the first list of suggestions in the app-path run (concurrency 1)",
        "seconds",
        SENT_APP,
        "summary.overall.median_first_seconds",
        field("summary", "overall", "median_first_seconds", digits=3),
    ),
    Spec(
        "sentences.laptop.median_round_seconds",
        "usefulness",
        "Median time to the full round, with the fill request where it was sent, in the app-path run",
        "seconds",
        SENT_APP,
        "summary.overall.median_seconds",
        field("summary", "overall", "median_seconds", digits=3),
    ),
    # The same scores without the test rows that are near copies of a training answer.
    Spec(
        "sentences.laptop.greedy.without_near_duplicates",
        "lift",
        "Sentences, tuned 4B on the laptop, greedy, on the test rows whose answer is not within one word "
        "of a training answer",
        "percent",
        LEAK_SENT,
        "scores_without_near_answers[check file].local_exact_without_near / rows_without_near",
        rows_without(SENT_CHECK, "local_exact"),
    ),
    Spec(
        "sentences.platform.tuned.without_near_duplicates",
        "lift",
        "Sentences, the platform's predictions of the tuned 4B, on the same rows without near copies",
        "percent",
        LEAK_SENT,
        "scores_without_near_answers[check file].platform_exact_without_near / rows_without_near",
        rows_without(SENT_CHECK, "platform_exact"),
    ),
    Spec(
        "sentences.laptop.app.exact3.without_near_duplicates",
        "usefulness",
        "Sentences, tuned 4B through the app's engine, exact among the suggestions shown, "
        "without near copies",
        "percent",
        LEAK_SENT,
        "scores_without_near_answers[local_score file].exact3_without_near / rows_without_near",
        rows_without(SENT_APP, "exact3"),
    ),
    Spec(
        "sentences.laptop.greedy.without_same_typed_near_duplicates",
        "lift",
        "Sentences, tuned 4B on the laptop, greedy, without the test rows that are within one word of a "
        "training answer under the same Typed line",
        "percent",
        LEAK_SENT,
        "scores_without_same_typed_near_answers[check file].local_exact_without_near / rows_without_near",
        rows_without(SENT_CHECK, "local_exact", "scores_without_same_typed_near_answers"),
    ),
    # Lift, answer buttons, on the platform (346 reviewed rows, exact JSON answer).
    Spec(
        "buttons.platform.qwen3.5-0.8b.untouched",
        "lift",
        "Answer buttons, untouched Qwen3.5-0.8B, exact JSON answer (platform; score only, "
        "no per-row answers)",
        "percent",
        BTN_EXPORT,
        "students[fae7eb3c].base_model_performance.binary",
        export("fae7eb3c-3846-40b2-8643-3ab4e49533c5", "base", BTN_ROWS),
        headline=True,
    ),
    Spec(
        "buttons.platform.qwen3.5-0.8b.tuned",
        "lift",
        "Answer buttons, tuned Qwen3.5-0.8B, 3 epochs (the app's model), exact JSON answer (platform; "
        "per-row answers in models/quick-replies/platform/predictions_tuned-qwen3.5-0.8b-e3_fae7eb3c.jsonl)",
        "percent",
        BTN_EXPORT,
        "students[fae7eb3c].tuned_model_performance.binary",
        export("fae7eb3c-3846-40b2-8643-3ab4e49533c5", "tuned", BTN_ROWS),
        headline=True,
    ),
    Spec(
        "buttons.platform.qwen3.5-0.8b.lift",
        "lift",
        "Answer buttons, tuned minus untouched Qwen3.5-0.8B, 3 epochs (platform's definition of lift; the "
        "untouched model often fails the JSON format)",
        "points",
        BTN_EXPORT,
        "students[fae7eb3c]: tuned binary - base binary",
        export_lift("fae7eb3c-3846-40b2-8643-3ab4e49533c5"),
    ),
    Spec(
        "buttons.laptop.gain_over_rules",
        "lift",
        "Answer buttons: what the tuned 0.8B adds over the app's own fallback, the built-in rules alone "
        "(tuned 0.8B with the rules for its unusable answers minus the rules alone, both on the laptop; the "
        "rules were tuned on this test set, so the gain is if anything understated)",
        "points",
        BTN_LAPTOP,
        "tables[tuned 0.8B, rules where unusable].exact - (also) tables[built-in rules].exact, of 346",
        lambda d, r: (
            round(100 * (_exact(d, "tuned 0.8B, rules") - _exact(r, "built-in rules")) / BTN_ROWS, 1),
            f"{_exact(d, 'tuned 0.8B, rules') - _exact(r, 'built-in rules')} of {BTN_ROWS} rows",
        ),
        also=BTN_RULES,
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
        "buttons.laptop.qwen3.5-0.8b.untouched",
        "lift",
        "Answer buttons, untouched 0.8B on the laptop (same llama.cpp server, adapter switched off per "
        "request), JSON mode, model alone, exact",
        "percent",
        BTN_UNTOUCHED,
        "tables[quick-replies (adapter scale 0)].exact",
        table("quick-replies (adapter scale 0"),
    ),
    Spec(
        "buttons.laptop.qwen3.5-0.8b.untouched.with-rules",
        "lift",
        "Answer buttons, untouched 0.8B with the built-in rules for its unusable answers, exact",
        "percent",
        BTN_UNTOUCHED,
        "tables[quick-replies, rules where unusable].exact",
        table("quick-replies, rules"),
    ),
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
    # What the app adds on top of the model since the five-way merge: options from rules (kind "scale") for
    # some questions the model calls open (eval/buttons_scale_check.py, from the saved answers, no model).
    Spec(
        "buttons.laptop.scale.open_rows_with_options",
        "lift",
        "Answer buttons: test rows labelled open where the app now adds options from rules (kind scale) "
        "after the tuned 0.8B said open; the model's own score is unchanged, and the rules add options to no "
        "row labelled yes_no or choice",
        "rows",
        BTN_SCALE,
        "scale_rows_on_open_labels, of open_rows",
        lambda d: (d["scale_rows_on_open_labels"], f"{d['scale_rows_on_open_labels']} of {d['open_rows']}"),
    ),
    Spec(
        "buttons.laptop.scale.app_equal_to_label",
        "lift",
        "Answer buttons: rows where what the app shows (tuned 0.8B, rules where unusable, scale options on "
        "top) equals the test label exactly",
        "rows",
        BTN_SCALE,
        "app_equal_to_label, of rows",
        lambda d: (d["app_equal_to_label"], f"{d['app_equal_to_label']} of {d['rows']}"),
    ),
    *(
        Spec(
            f"buttons.laptop.scale.judged_{verdict}",
            "lift",
            f"Answer buttons: of the open rows with scale options added, those judged {verdict} for their "
            "question (judged by an AI coding agent reading each row, not by people; not a measurement)",
            "rows",
            BTN_SCALE,
            f"verdicts.{verdict}, of scale_rows",
            (lambda v: lambda d: (d["verdicts"][v], f"{d['verdicts'][v]} of {d['scale_rows']}"))(verdict),
        )
        for verdict in ("helpful", "harmless", "wrong")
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
        "Sentences reached by correcting words (by taps only or with a word typed in full)",
        "percent",
        KEYS,
        "summary.overall.corrected",
        summary("overall", "", "corrected", 100),
    ),
    Spec(
        "keys.corrected_taps_only",
        "usefulness",
        "Sentences fixed by tapping wrong words and picking alternatives only, no word typed in full",
        "percent",
        KEYS,
        "summary.overall.corrected_taps_only",
        summary("overall", "", "corrected_taps_only", 100),
    ),
    Spec(
        "keys.corrected_with_typed_word",
        "usefulness",
        "Sentences that needed at least one word typed in full during the correction",
        "percent",
        KEYS,
        "summary.overall.corrected_with_typed_word",
        summary("overall", "", "corrected_with_typed_word", 100),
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
    # Usefulness: looks at the suggestions per sentence (eval/looks_count.py, from the saved simulation rows).
    Spec(
        "looks.one-letter",
        "usefulness",
        "Looks at the suggestions per sentence with Iota: one after typing blind, plus one per "
        "correction (simulated careful user)",
        "looks",
        LOOKS,
        "overall.one_letter_looks_per_sentence",
        field("overall", "one_letter_looks_per_sentence"),
    ),
    Spec(
        "looks.one-letter.strict",
        "usefulness",
        "Looks per sentence with Iota, counting two per correction (alternatives, then the re-formed "
        "sentences)",
        "looks",
        LOOKS,
        "overall.one_letter_looks_strict_per_sentence",
        field("overall", "one_letter_looks_strict_per_sentence"),
    ),
    Spec(
        "looks.word-completion",
        "usefulness",
        "Looks per sentence with word completion: at least one per word (a lower bound)",
        "looks",
        LOOKS,
        "overall.word_completion_looks_per_sentence",
        field("overall", "word_completion_looks_per_sentence"),
    ),
    # Usefulness: own sentences first, measured (eval/phrase_day.py: the test rows replayed with the phrase
    # store filling up, the engine's own _compose, with and without the heard-line rule).
    *(
        Spec(
            f"phrase_day.{slug}",
            "usefulness",
            wording,
            "rows",
            PHRASE_DAY,
            f"summary[{replay}].{key}, of {of}",
            (
                lambda r, k, o: (
                    lambda d: (
                        d["summary"][r][k],
                        f"{d['summary'][r][k]} of {d['summary'][r][o]}",
                    )
                )
            )(replay, key, of),
        )
        for slug, replay, key, of, wording in (
            (
                "one_day.turns_with_a_said_before_sentence",
                "one day",
                "turns_with_a_said_before_sentence",
                "turns",
                "One day of the 198 test turns in order, the store filling up: turns where a sentence said "
                "earlier that day fits the letters",
            ),
            (
                "pairs.without_rule.said_before_first_and_wrong",
                "same letters, another question",
                "without_rule_said_before_first_and_wrong",
                "turns",
                "Same letters after another question (the 30 minimal pairs, both orders): turns where, "
                "without the heard-line rule, the sentence said before would be first and wrong",
            ),
            (
                "pairs.with_rule.said_before_first",
                "same letters, another question",
                "said_before_first_with_rule",
                "turns",
                "The same turns with the rule (the app): the sentence said before still first (all wrong); "
                "from saved greedy answers, a lower bound",
            ),
            (
                "pairs.with_rule.first_right",
                "same letters, another question",
                "first_right_with_rule",
                "turns",
                "The same turns with the rule: first suggestion right (the model's own guess)",
            ),
            (
                "next_day.said_before_first",
                "the next day",
                "said_before_first_with_rule",
                "turns",
                "The next day (the same 198 turns again, the store holding the first day), with the rule: "
                "a sentence said before takes first place",
            ),
            (
                "next_day.said_before_first_right",
                "the next day",
                "said_before_first_with_rule_right",
                "said_before_first_with_rule",
                "The next day, with the rule: the sentence said before in first place is the one the user "
                "wants",
            ),
            (
                "next_day.rule_moves_right_sentence_second",
                "the next day",
                "rule_puts_a_right_said_before_sentence_second",
                "... of them after a heard line",
                "The next day: turns after a heard line where the rule puts the model's guess first and the "
                "right sentence said before second (the rule's cost; from the saved top three, an upper "
                "bound)",
            ),
            (
                "next_day.store_brings_sentence_into_view",
                "the next day",
                "store_brings_the_sentence_into_view",
                "turns",
                "The next day: turns where the store brings the wanted sentence into the three shown",
            ),
        )
    ),
    Spec(
        "phrase_day.next_day.presses_per_sentence_with_store",
        "usefulness",
        "Key presses per sentence on the next day with the store (the saved simulation's presses, the "
        "typing plus one tap where the store shows the sentence the model did not)",
        "presses",
        PHRASE_DAY,
        "summary[the next day].presses_per_sentence_with_store",
        lambda d: (d["summary"]["the next day"]["presses_per_sentence_with_store"], None),
    ),
    # A second baseline for the key presses: a word-completion keyboard with three suggestions, no model.
    Spec(
        "keys.wordcomplete.presses_per_sentence",
        "usefulness",
        "Key presses per sentence with word completion (three suggestions, bigram counts of the training "
        "answers, no model, the heard sentence not used)",
        "presses",
        WORDCOMPLETE,
        "summary.overall.presses_per_sentence",
        summary("overall", "", "presses_per_sentence"),
    ),
    Spec(
        "keys.wordcomplete.saved",
        "usefulness",
        "Key presses saved by that word-completion keyboard against typing in full",
        "percent",
        WORDCOMPLETE,
        "summary.overall.saved",
        summary("overall", "", "saved", 100),
    ),
    Spec(
        "keys.wordcomplete.other_spoke_first.presses_per_sentence",
        "usefulness",
        "Key presses per sentence with word completion when the other person spoke first",
        "presses",
        WORDCOMPLETE,
        "summary.heard.other spoke first.presses_per_sentence",
        summary("heard", "other spoke first", "presses_per_sentence"),
    ),
    Spec(
        "keys.other_spoke_first.presses_per_sentence",
        "usefulness",
        "Key presses per sentence with the tuned 4B when the other person spoke first",
        "presses",
        KEYS,
        "summary.heard.other spoke first.presses_per_sentence",
        summary("heard", "other spoke first", "presses_per_sentence"),
    ),
    Spec(
        "keys.user_starts.presses_per_sentence",
        "usefulness",
        "Key presses per sentence with the tuned 4B when the user speaks first (nothing heard)",
        "presses",
        KEYS,
        "summary.heard.user starts.presses_per_sentence",
        summary("heard", "user starts", "presses_per_sentence"),
    ),
    Spec(
        "keys.wordcomplete.user_starts.presses_per_sentence",
        "usefulness",
        "Key presses per sentence with word completion when the user speaks first",
        "presses",
        WORDCOMPLETE,
        "summary.heard.user starts.presses_per_sentence",
        summary("heard", "user starts", "presses_per_sentence"),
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
        "speed.suggestion_round.with_fill",
        "usefulness",
        "One round of suggestions plus the fill request (sent when fewer than three different sentences came "
        "back), median of 24",
        "seconds",
        SPEED,
        "greedy+n6+fill3.median_s",
        field("greedy+n6+fill3", "median_s"),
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
        "leakage.sentences.near_answers_in_train",
        "leakage",
        "Sentence test rows whose answer is within one word (replaced, added or dropped) of a "
        "training answer",
        "rows",
        LEAK_SENT,
        "near_answers_in_train",
        field("near_answers_in_train"),
    ),
    Spec(
        "leakage.sentences.near_answers_same_typed_in_train",
        "leakage",
        "Sentence test rows within one word of a training answer that has the same Typed line",
        "rows",
        LEAK_SENT,
        "near_answers_same_typed_in_train",
        field("near_answers_same_typed_in_train"),
    ),
    Spec(
        "leakage.buttons.near_inputs_in_train",
        "leakage",
        "Answer-button test rows whose Heard line is within one word of a training Heard line",
        "rows",
        LEAK_BTN,
        "near_inputs_in_train",
        field("near_inputs_in_train"),
    ),
    # Where the data came from.
    Spec(
        "data.sentences.training_rows",
        "data",
        "Training rows of the sentence model, written by fix_rows.py from the teacher's generated rows",
        "rows",
        SENT_DATA,
        "train.rows_written",
        field("train", "rows_written"),
    ),
    Spec(
        "data.sentences.generated_rows",
        "data",
        "Rows the teacher generated for training (six generation runs) before fix_rows.py",
        "rows",
        SENT_DATA,
        "train.generated_rows",
        field("train", "generated_rows"),
    ),
    Spec(
        "data.sentences.test_rows_read",
        "data",
        "Generated test rows read by hand (after fix_rows.py); 198 were kept",
        "rows",
        SENT_DATA,
        "test.after_fix_rows",
        field("test", "after_fix_rows"),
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

SPECS += hub_specs()

# What we tried after round 1 (29 Nov): trainings and evaluations that are not in the app.
LATER = "models/initials-expand/platform/later_runs.json"
SHORT_ROWS = 255
LATER_RUNS = [
    ("S2.1", "Qwen3.5-4B, 2 epochs, 28,144 rows (round 1 + short-answer rows)"),
    ("S2.2", "Qwen3.5-4B, 3 epochs, 28,144 rows"),
    ("S2.3", "Qwen3.5-2B, 4 epochs, 28,144 rows"),
    ("S2.4", "Qwen3.5-4B, 2 epochs, 28,144 rows (as S2.1), scored on the short-answer test"),
    ("W1", "Qwen3-4B-Instruct-2507, 3 epochs, 19,907 rows (other student)"),
    ("W2", "Qwen3.5-4B, 3 epochs, 19,907 rows, learning rate 1e-4"),
    ("W3", "Qwen3.5-4B, 3 epochs, 19,907 rows, learning rate 4e-4"),
    ("W4", "Qwen3.5-4B, 3 epochs, 19,907 rows, LoRA rank 128"),
    ("W5", "Qwen3.5-4B, 3 epochs, 19,907 rows, effective batch 32"),
    ("W6", "Qwen3.5-4B, 3 epochs, 19,907 rows (control)"),
    ("B1", "Qwen3.5-4B, 2 epochs, 32,873 rows"),
    ("B2", "Qwen3.5-4B, 2 epochs, 47,190 rows"),
    ("B3", "Qwen3.5-4B, 1 epoch, 47,190 rows"),
    ("B3.2", "Qwen3.5-4B, 1 epoch, 47,190 rows (as B3, another random seed)"),
    ("B4", "Qwen3.5-2B, 5 epochs, 47,190 rows"),
]


def later_run(label: str, which: str) -> Callable[[Any], tuple[float, str]]:
    def read(data: Any) -> tuple[float, str]:
        s = next(s for s in data["students"] if s["label"] == label)
        rows = SHORT_ROWS if "test_short_v1" in s["test_set"] else SENT_ROWS
        return pct(round(s[f"{which}_model_performance"]["binary"] * rows), rows)

    return read


def later_untouched_4b(pick: Callable[..., float]) -> Callable[[Any], tuple[float, None]]:
    def read(data: Any) -> tuple[float, None]:
        base = [
            s["base_model_performance"]["binary"]
            for s in data["students"]
            if s["model"] == "Qwen3.5-4B" and "test.jsonl" in s["test_set"]
        ]
        return pct(round(pick(base) * SENT_ROWS), SENT_ROWS)[0], None

    return read


def later_eval(note: str) -> Callable[[Any], tuple[float, str]]:
    def read(data: Any) -> tuple[float, str]:
        e = next(e for e in data["short_test_evaluations"] if e["note"] == note)
        return pct(round(e["teacher_performance"]["binary"] * SHORT_ROWS), SHORT_ROWS)

    return read


def later_deployed(label: str, split: str) -> Callable[[Any], tuple[float, str]]:
    def read(data: Any) -> tuple[float, str]:
        d = next(d for d in data["deployments"] if d["label"] == label)
        return pct(d[f"{split}_exact"], d[f"{split}_rows"])

    return read


SPECS += [
    Spec(
        f"tried.platform.{label.lower()}.tuned",
        "lift",
        f"Tried, not in the app: {label}, {what}, exact on the first guess (platform)",
        "percent",
        LATER,
        f"students[{label}].tuned_model_performance.binary",
        later_run(label, "tuned"),
        headline=label == "B3",  # the best run so far, its own row in the README summary table
    )
    for label, what in LATER_RUNS
]
SPECS += [
    Spec(
        "tried.platform.qwen3.5-4b.untouched.lowest",
        "lift",
        "Untouched Qwen3.5-4B on the 198 rows, lowest of the platform's scores in the later 4B jobs",
        "percent",
        LATER,
        "min students[Qwen3.5-4B, test.jsonl].base_model_performance.binary",
        later_untouched_4b(min),
    ),
    Spec(
        "tried.platform.qwen3.5-4b.untouched.highest",
        "lift",
        "Untouched Qwen3.5-4B on the 198 rows, highest of the platform's scores in the later 4B jobs",
        "percent",
        LATER,
        "max students[Qwen3.5-4B, test.jsonl].base_model_performance.binary",
        later_untouched_4b(max),
    ),
    Spec(
        "tried.short.platform.qwen3.5-4b.untouched",
        "lift",
        "Short-answer test (255 rows): untouched Qwen3.5-4B (platform, S2.4's job)",
        "percent",
        LATER,
        "students[S2.4].base_model_performance.binary",
        later_run("S2.4", "base"),
    ),
    Spec(
        "tried.short.platform.teacher.run1",
        "lift",
        "Short-answer test: teacher zai.glm-5.3-low-thinking, run 1 (platform)",
        "percent",
        LATER,
        "short_test_evaluations[teacher, run 1].teacher_performance.binary",
        later_eval("teacher, run 1"),
    ),
    Spec(
        "tried.short.platform.teacher.run2",
        "lift",
        "Short-answer test: teacher zai.glm-5.3-low-thinking, run 2 (platform)",
        "percent",
        LATER,
        "short_test_evaluations[teacher, run 2].teacher_performance.binary",
        later_eval("teacher, run 2"),
    ),
    Spec(
        "tried.short.platform.gemini",
        "lift",
        "Short-answer test: Gemini 3.8 Flash (platform)",
        "percent",
        LATER,
        "short_test_evaluations[Gemini 3.8 Flash].teacher_performance.binary",
        later_eval("Gemini 3.8 Flash"),
    ),
    *[
        Spec(
            f"tried.short.deployed.{label.lower().replace('.', '')}",
            "lift",
            f"Short-answer test: {label} hosted on the platform, every row at temperature 0"
            + (" (the app's model)" if label == "S1.2" else ", not in the app"),
            "percent",
            LATER,
            f"deployments[{label}].short_exact / short_rows",
            later_deployed(label, "short"),
        )
        for label in ("S1.2", "S2.1", "B3")
    ],
    Spec(
        "tried.deployed.b3.test_v1",
        "lift",
        "B3 hosted on the platform, the 198 rows at temperature 0 (its training job's own score: 58.1%)",
        "percent",
        LATER,
        "deployments[B3].v1_exact / v1_rows",
        later_deployed("B3", "v1"),
    ),
    Spec(
        "tried.laptop.short.6c3bc265",
        "usefulness",
        "Short-answer test on the laptop: the app's tuned 4B (6c3bc265), greedy with the app's grammar",
        "percent",
        "eval/results/sentences_4b-6c3bc265-vulkan_app-grammar_short-v1.json",
        "summary.exact / summary.rows",
        sentences(),
    ),
    Spec(
        "tried.laptop.short.5c33b67a",
        "usefulness",
        "Short-answer test on the laptop: B3 (5c33b67a, not in the app), greedy with the app's grammar",
        "percent",
        "eval/results/sentences_4b-5c33b67a-vulkan_app-grammar_short-v1.json",
        "summary.exact / summary.rows",
        sentences(),
    ),
    Spec(
        "tried.laptop.test_v1.5c33b67a",
        "usefulness",
        "The 198 rows on the laptop: B3 (5c33b67a, not in the app), greedy with the app's grammar",
        "percent",
        "eval/results/sentences_4b-5c33b67a-vulkan_app-grammar.json",
        "summary.exact / summary.rows",
        sentences(),
        headline=True,
    ),
]


def collect(root: Path = ROOT) -> dict[str, Any]:
    cache: dict[str, Any] = {}
    results = []
    for spec in SPECS:
        for source in (spec.source, spec.also):
            if source is not None and source not in cache:
                cache[source] = json.loads((root / source).read_text(encoding="utf-8"))
        if spec.also is None:
            value, count = spec.read(cache[spec.source])
        else:
            value, count = spec.read(cache[spec.source], cache[spec.also])
        entry: dict[str, Any] = {
            "id": spec.id,
            "criterion": spec.criterion,
            "value": value,
            "unit": spec.unit,
            "wording": spec.wording,
            "source": spec.source,
            "field": spec.field,
        }
        if spec.also:
            entry["also_source"] = spec.also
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
