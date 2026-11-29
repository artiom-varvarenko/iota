"""Key presses a careful user needs to say the exact sentence, against typing it in full.

The simulated user, for each test row:
1. types the tokens of the Typed line (one press per character);
2. looks at the three suggestions; if the exact sentence is there, taps it (one press) and is done;
3. otherwise finds the first wrong word in the top suggestion and taps it (one press); if the right word is
   among the alternatives, taps it (one press), else types that word in full in its place (one press per
   character, plus a tap on the word key and one to submit it);
4. lets the engine suggest again and goes back to step 2, until the sentence is exact or every word is fixed.

The typed line after a fix is the app's `alt` rule: the top suggestion's words up to the fixed one, as whole
words, then the original tokens after it. Typing the sentence in full costs its characters, spaces included.
If the engine shows nothing at some point, the user types the whole sentence in full on top of what they
already pressed (outcome "typed in full").

The phrase store is empty (see harness.py), so sentences said before never rank first here and the rule for
them (first when nothing was heard or when the model also wrote them, else second) never applies: the
numbers measure the model and the engine alone.

    uv run python eval/keypress_sim.py --test models/initials-expand/test.jsonl --limit 30
    uv run python eval/keypress_sim.py --fake --limit 10
    uv run python eval/keypress_sim.py --from-saved eval/results/keypress_sim_<label>.json   # no model

"Fixed by taps only" counts the corrected sentences that needed no word typed in full; "fixed with a typed
word" those where at least one word had to be typed in full (a `type_word` step). `--from-saved` recomputes
the summary and the report of a saved run from its rows, without asking any model.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness  # noqa: E402
from harness import Row  # noqa: E402

from oneletter import text  # noqa: E402

log = logging.getLogger("oneletter.eval.keys")

K_SUGGESTIONS = 3
K_ALTERNATIVES = 6  # the engine's default; what the app shows


@dataclass
class Step:
    action: str  # "type" | "say" | "correct" | "alt" | "type_word" | "type_all"
    presses: int
    detail: str = ""


@dataclass
class SimResult:
    index: int
    reference: str
    presses: int
    full_chars: int
    first_look: bool  # the exact sentence was among the first three suggestions
    outcome: str  # "first look" | "corrected" | "typed in full"
    corrections: int
    steps: list[Step] = field(default_factory=list)
    error: str | None = None

    @property
    def saved(self) -> float:
        return 1 - self.presses / self.full_chars


def full_cost(words: list[str]) -> int:
    """Typing the sentence in full: its characters, spaces included."""
    return len(" ".join(words))


def first_wrong(shown: list[str], target: list[str]) -> int | None:
    for i, (a, b) in enumerate(zip(shown, target, strict=False)):
        if a != b:
            return i
    return None if len(shown) == len(target) else min(len(shown), len(target))


async def simulate_row(engine: Any, row: Row) -> SimResult:
    target = row.target
    typed = list(row.tokens)
    steps = [Step("type", text.keys_cost(typed), " ".join(typed))]
    result = SimResult(
        index=row.index,
        reference=row.sentence,
        presses=0,
        full_chars=full_cost(target),
        first_look=False,
        outcome="typed in full",
        corrections=0,
        steps=steps,
    )
    fixed = 0  # words at the start of the sentence that are typed as whole words now
    try:
        for round_no in range(len(target) + 1):
            shown = [list(s.words) for s in (await engine.suggest(row.heard, typed, K_SUGGESTIONS))]
            shown = shown[:K_SUGGESTIONS]
            if target in shown:
                steps.append(Step("say", 1, f"suggestion {shown.index(target) + 1}"))
                result.first_look = round_no == 0
                result.outcome = "first look" if round_no == 0 else "corrected"
                break
            if not shown:
                steps.append(Step("type_all", full_cost(target), "no suggestion shown"))
                break
            top = shown[0]
            i = first_wrong(top, target)
            if i is None or i >= len(target) or len(top) != len(target) or i < fixed:
                # The engine broke its own contract (wrong length, or changed a fixed word): give up.
                steps.append(Step("type_all", full_cost(target), f"top suggestion unusable: {' '.join(top)}"))
                break
            steps.append(Step("correct", 1, f"word {i + 1}: {top[i]}"))
            options = await engine.alternatives(row.heard, typed, top, i, K_ALTERNATIVES)
            if target[i] in options:
                steps.append(Step("alt", 1, target[i]))
            else:
                # The letters, plus the word key and the submit that the phone needs to take a whole word.
                steps.append(Step("type_word", len(target[i]) + 2, target[i]))
            result.corrections += 1
            # The app's `alt` rule: the fixed words are locked whole words ("I", "A" in upper case).
            typed = [text.locked(w) for w in target[: i + 1]] + typed[i + 1 :]
            fixed = i + 1
        else:
            steps.append(Step("type_all", full_cost(target), "still wrong after every word was fixed"))
    except Exception as exc:  # one bad row must not stop the run; count it as typed in full
        log.warning("row %d: %s", row.index, exc)
        result.error = f"{type(exc).__name__}: {exc}"
        steps.append(Step("type_all", full_cost(target), "engine error"))
        result.outcome = "typed in full"
        result.first_look = False
    result.presses = sum(s.presses for s in steps)
    return result


def typed_words(r: SimResult) -> int:
    """Words the user had to type in full while correcting this sentence."""
    return sum(s.action == "type_word" for s in r.steps)


def summarise(results: list[SimResult]) -> dict:
    n = len(results)
    presses = sum(r.presses for r in results)
    full = sum(r.full_chars for r in results)
    corrected = [r for r in results if r.outcome == "corrected"]
    return {
        "rows": n,
        "presses_per_sentence": presses / n,
        "full_chars_per_sentence": full / n,
        "saved": 1 - presses / full,  # over all characters, so long sentences weigh more
        "saved_mean": sum(r.saved for r in results) / n,  # each sentence weighs the same
        "first_look": sum(r.first_look for r in results) / n,
        "corrected": len(corrected) / n,  # by taps only or with a typed word: the two below together
        "corrected_taps_only": sum(typed_words(r) == 0 for r in corrected) / n,
        "corrected_with_typed_word": sum(typed_words(r) > 0 for r in corrected) / n,
        "typed_in_full": sum(r.outcome == "typed in full" for r in results) / n,
        "corrections_per_sentence": sum(r.corrections for r in results) / n,
        "typed_words_per_sentence": sum(typed_words(r) for r in results) / n,
    }


def markdown(setup: harness.Setup, test: str, grouped: dict, run_at: str | None = None) -> str:
    lines = harness.header(
        "Key presses to say the exact sentence", setup, test, grouped["overall"]["rows"], run_at
    )
    lines += harness.table(
        [
            "Rows",
            "Presses",
            "Full typing",
            "Saved",
            "Right at first look",
            "Fixed by taps only",
            "Fixed with a typed word",
            "Typed in full",
        ],
        grouped,
        lambda s: [
            str(s["rows"]),
            f"{s['presses_per_sentence']:.1f}",
            f"{s['full_chars_per_sentence']:.1f}",
            harness.pct(s["saved"]),
            harness.pct(s["first_look"]),
            harness.pct(s["corrected_taps_only"]),
            harness.pct(s["corrected_with_typed_word"]),
            harness.pct(s["typed_in_full"]),
        ],
    )
    lines += [
        "",
        "Presses and full typing are per sentence. Saved = 1 - presses / characters of the sentences typed in"
        " full (spaces included). Right at first look: the exact sentence was among the first three"
        " suggestions. Fixed by taps only: reached by tapping wrong words and picking alternatives, with no"
        " word typed in full. Fixed with a typed word: at least one word had to be typed in full (its"
        " letters, the word key and a submit). Typed in full: the engine showed nothing usable. Every"
        " simulated sentence ends exact; the columns say how it got there.",
        "",
    ]
    return "\n".join(lines)


def to_json(r: SimResult) -> dict:
    d = asdict(r)
    d["saved"] = round(r.saved, 4)
    return d


def from_json(d: dict) -> SimResult:
    """A saved row back as a SimResult (the inverse of to_json)."""
    keep = {k: v for k, v in d.items() if k not in ("steps", "saved")}
    return SimResult(**keep, steps=[Step(**s) for s in d.get("steps", [])])


def resummarise(path: Path, test: str) -> tuple[dict, str]:
    """Recompute the summary and the report of a saved run from its rows; no model is asked."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    results = [from_json(d) for d in payload["rows"]]
    by_index = {r.index: r for r in harness.load_rows(harness.repo_path(test))}
    rows = [by_index[r.index] for r in results]
    grouped = harness.by_group(rows, results, summarise)
    payload["summary"] = grouped
    run_at = payload.get("run_at") or harness.saved_run_at(path.with_suffix(".md"))
    payload["run_at"] = run_at
    setup = harness.Setup(engine=None, model=payload["model"], settings=payload["settings"], closers=[])
    return payload, markdown(setup, payload.get("test", test), grouped, run_at)


async def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    harness.add_common_args(parser)
    parser.add_argument("--from-saved", type=Path, default=None,
                        help="recompute the summary of a saved .json from its rows (no model)")  # fmt: skip
    args = parser.parse_args(argv)
    harness.check_args(parser, args)
    harness.setup_logging(args.verbose)
    if args.from_saved:
        payload, report = resummarise(harness.repo_path(str(args.from_saved)), args.test)
        stem = harness.write_saved(args.from_saved, payload, report)
        sys.stdout.write(report + f"\nRewritten: {stem}.json and {stem}.md\n")
        return 0
    rows = harness.load_rows(harness.repo_path(args.test), args.limit)
    setup = await harness.build(args)
    try:
        log.info("simulating %d rows against %s", len(rows), setup.model)
        results = await harness.run_all(rows, lambda r: simulate_row(setup.engine, r), args.concurrency)
    finally:
        await setup.close()
    grouped = harness.by_group(rows, results, summarise)
    run_at = harness.now()
    payload = {
        "model": setup.model,
        "test": Path(args.test).name,
        "settings": setup.settings,
        "run_at": run_at,
        "summary": grouped,
        "rows": [to_json(r) for r in results],
    }
    report = markdown(setup, args.test, grouped, run_at)
    stem = harness.write_results("keypress_sim", args.label or setup.model, payload, report)
    sys.stdout.write(report)
    sys.stdout.write(f"\nWritten: {stem}.json and {stem}.md\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
