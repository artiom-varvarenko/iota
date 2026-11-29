"""Same letters, different question: score minimal pairs as sets.

    uv run python eval/context_check.py --label 4b-tuned-vulkan
    uv run python eval/context_check.py --lora-scale 0 --label 4b-untouched-vulkan
    uv run python eval/context_check.py --label 4b-tuned-vulkan --train <training upload.jsonl>

Each pair in models/initials-expand/context_pairs.jsonl has the same typed letters after two different heard
lines, and two different wanted sentences. The letters are computed from the sentences by code (and checked
here again). The pairs were written by an AI coding agent for this check: not by the teacher, not by people,
and not reviewed by people. A pair scores "both right" when the model's first (greedy) sentence is exactly the
wanted one for both heard lines, "one right" or "neither". Requests are the app's (eval/sentence_baselines.py:
contract prompt, app grammar, temperature 0, thinking off), one at a time.

With --train, the result also records how many wanted sentences occur in the training answers (exactly, and
within one word, eval/leakage_check.py's rule); the training file itself is not in this repo.
Writes results/context_pairs_<label>.json and .md.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import leakage_check as lc  # noqa: E402
import sentence_baselines as sb  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PAIRS = ROOT / "models/initials-expand/context_pairs.jsonl"
RESULTS = Path(__file__).resolve().parent / "results"


def load_pairs(path: Path = PAIRS) -> list[dict]:
    pairs = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    for p in pairs:
        for side in ("a", "b"):
            if " ".join(w[0] for w in p[side]["want"].split()) != p["typed"]:
                raise ValueError(f"pair {p['pair']}: letters do not match '{p[side]['want']}'")
        if p["a"]["want"] == p["b"]["want"] or p["a"]["heard"] == p["b"]["heard"]:
            raise ValueError(f"pair {p['pair']}: the two sides must differ")
    return pairs


def score(results: list[dict]) -> dict:
    counts = {"both right": 0, "one right": 0, "neither": 0}
    for r in results:
        right = r["a"]["exact"] + r["b"]["exact"]
        counts[{2: "both right", 1: "one right", 0: "neither"}[right]] += 1
    sides = sum(r["a"]["exact"] + r["b"]["exact"] for r in results)
    same_answer = sum(r["a"]["answer"] == r["b"]["answer"] for r in results)
    return {"pairs": len(results), **counts, "sentences_right": sides, "sentences": 2 * len(results),
            "pairs_with_the_same_answer_twice": same_answer}  # fmt: skip


def leakage(pairs: list[dict], train_path: Path) -> dict:
    train = lc.read_pairs(train_path)
    exact = {lc.words(a) for _, a in train}
    by_len: dict[int, list[tuple[str, ...]]] = defaultdict(list)
    for w in exact:
        by_len[len(w)].append(w)
    wants = [lc.words(p[s]["want"]) for p in pairs for s in ("a", "b")]
    near = sum(
        any(lc.within_one_word(w, t) for n in (len(w) - 1, len(w), len(w) + 1) for t in by_len[n])
        for w in wants
    )
    return {"train_rows": len(train), "train_sha256": lc.sha256(train_path), "wanted_sentences": len(wants),
            "in_train_answers_exactly": sum(w in exact for w in wants),
            "within_one_word_of_a_train_answer": near}  # fmt: skip


def side_text(side: dict) -> str:
    verdict = "right" if side["exact"] else f"want {side['want']!r}"
    return f"{side['heard']} -> {side['answer']!r} ({verdict})"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--url", default="http://127.0.0.1:8083/v1")
    p.add_argument("--lora-scale", type=float, default=None)
    p.add_argument("--train", type=Path, default=None)
    p.add_argument("--label", required=True)
    args = p.parse_args(argv)

    system = json.loads(sb.CONTRACT.read_text(encoding="utf-8"))["task_description"]
    pairs = load_pairs()
    results = []
    for pair in pairs:
        r: dict = {"pair": pair["pair"], "typed": pair["typed"]}
        for side in ("a", "b"):
            user = f"Heard: {pair[side]['heard']}\nTyped: {pair['typed']}"
            answer, _ = sb.ask(args.url, sb.request_body(system, user, [], args.lora_scale))
            r[side] = {**pair[side], "answer": answer, "exact": answer == pair[side]["want"]}
        results.append(r)
    summary = score(results)
    if args.lora_scale is None:
        adapter = "on (server default)"
    else:
        adapter = "off for every request" if args.lora_scale == 0 else f"scale {args.lora_scale}"
    doc: dict = {
        "setup": {
            "pairs_file": str(PAIRS.relative_to(ROOT)),
            "lora_scale": args.lora_scale,
            "adapter": adapter,
            "requests": "as eval/sentence_baselines.py: app grammar, greedy, thinking off, one at a time",
            "written_by": "an AI coding agent for this check; not the teacher, not people",
        },
        "summary": summary,
        "pairs": results,
    }
    if args.train:
        doc["leakage"] = leakage(pairs, args.train)
    RESULTS.mkdir(exist_ok=True)
    base = RESULTS / f"context_pairs_{args.label}"
    base.with_suffix(".json").write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    lines = [
        f"# Same letters, different question: {args.label}",
        "",
        "| pairs | both right | one right | neither | sentences right |",
        "|---|---|---|---|---|",
        f"| {summary['pairs']} | {summary['both right']} | {summary['one right']} | {summary['neither']} | "
        f"{summary['sentences_right']} of {summary['sentences']} |",
        "",
    ]
    if "leakage" in doc:
        lk = doc["leakage"]
        lines += [
            f"Wanted sentences in the training answers: {lk['in_train_answers_exactly']} of "
            f"{lk['wanted_sentences']} exactly, {lk['within_one_word_of_a_train_answer']} within one word.",
            "",
        ]
    for r in results:
        a, b = r["a"], r["b"]
        lines.append(f"- `{r['typed']}`: {side_text(a)}; {side_text(b)}")
    shown = ["<training upload.jsonl>" if "/" in a else a for a in (argv or sys.argv[1:])]
    lines += ["", "Command: python eval/context_check.py " + " ".join(shown)]
    base.with_suffix(".md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    sys.stdout.write(json.dumps(summary) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
