"""Time for one round of suggestions (and of word alternatives) for several ways of asking the model.

Each round is what the app sends for one key press, run one round at a time (as a single user would), on
real test rows, after a warm-up. Only the model requests are timed; the engine's ranking takes microseconds.

    uv run python eval/speed_bench.py --base-url http://127.0.0.1:8083/v1 --rounds 24 --label 4b-q6k

Variants for suggestions (samples = 6, temperature 0.8, as in the config):
- separate: one greedy request plus six sampled requests, all in parallel (the old way);
- greedy+n6: one greedy request plus ONE sampled request with "n": 6, in parallel;
- greedy+n6+fill3: as greedy+n6, plus one request with "n": 3 at temperature 1.2 for empty slots;
- n7: one request with "n": 7 at temperature 0.8 and no greedy request;
- greedy+n4: one greedy request plus one request with "n": 4.
Variants for alternatives (8 samples, temperature 1.0, the shown word excluded by the grammar):
- alt-separate: eight requests in parallel (the old way); alt-n8: one request with "n": 8.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time
from collections.abc import Awaitable, Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness  # noqa: E402

from oneletter import text  # noqa: E402
from oneletter.llm import LlamaServer, build_grammar  # noqa: E402

MAX_TOKENS = 12 + 6 * text.MAX_TOKENS


Variant = Callable[[harness.Row], Awaitable[list[str]]]


def suggest_variants(llm: LlamaServer, system: str) -> dict[str, Variant]:
    def one(user: str, grammar: str, temperature: float, seed: int) -> Awaitable[str]:
        return llm.complete(system, user, grammar=grammar, temperature=temperature, seed=seed,
                            max_tokens=MAX_TOKENS)  # fmt: skip

    def many(user: str, grammar: str, n: int, temperature: float, seed: int) -> Awaitable[list[str]]:
        return llm.complete_many(system, user, n, grammar=grammar, temperature=temperature, seed=seed,
                                 max_tokens=MAX_TOKENS)  # fmt: skip

    def args(row: harness.Row) -> tuple[str, str]:
        return text.user_message(row.heard, row.tokens), build_grammar(row.tokens)

    async def separate(row: harness.Row) -> list[str]:
        user, g = args(row)
        return list(await asyncio.gather(one(user, g, 0.0, 0), *(one(user, g, 0.8, s) for s in range(1, 7))))

    async def greedy_n(row: harness.Row, n: int, fill: int = 0) -> list[str]:
        user, g = args(row)
        calls = [one(user, g, 0.0, 0), many(user, g, n, 0.8, 1)]
        if fill:
            calls.append(many(user, g, fill, 1.2, 50))
        got = await asyncio.gather(*calls)
        return [got[0], *[a for part in got[1:] for a in part]]

    async def n7(row: harness.Row) -> list[str]:
        user, g = args(row)
        return await many(user, g, 7, 0.8, 1)

    return {
        "separate": separate,
        "greedy+n6": lambda r: greedy_n(r, 6),
        "greedy+n6+fill3": lambda r: greedy_n(r, 6, 3),
        "n7": n7,
        "greedy+n4": lambda r: greedy_n(r, 4),
    }


def alt_variants(llm: LlamaServer, system: str) -> dict[str, Variant]:
    def args(row: harness.Row) -> tuple[str, str, int]:
        # Correct the middle word of the reference, as a user fixing a wrong guess would.
        index = len(row.target) // 2
        words = row.target
        asked = [text.locked(w) for w in words[:index]] + [words[index][0]] + list(row.tokens[index + 1 :])
        grammar = build_grammar(asked, {index: words[index]})
        return text.user_message(row.heard, asked), grammar, 4 + 4 * len(asked)

    async def separate(row: harness.Row) -> list[str]:
        user, g, mt = args(row)
        calls = [
            llm.complete(system, user, grammar=g, temperature=1.0, seed=100 + i, max_tokens=mt)
            for i in range(8)
        ]
        return list(await asyncio.gather(*calls))

    async def n8(row: harness.Row) -> list[str]:
        user, g, mt = args(row)
        return await llm.complete_many(system, user, 8, grammar=g, temperature=1.0, seed=100, max_tokens=mt)

    return {"alt-separate": separate, "alt-n8": n8}


async def time_variant(work: Variant, rows: list[harness.Row], warmup: int) -> dict:
    for row in rows[:warmup]:
        await work(row)
    seconds: list[float] = []
    distinct: list[int] = []
    for row in rows[warmup:]:
        start = time.perf_counter()
        answers = await work(row)
        seconds.append(time.perf_counter() - start)
        distinct.append(len({a for a in answers if a}))
    return {
        "rounds": len(seconds),
        "median_s": round(statistics.median(seconds), 3),
        "p90_s": round(sorted(seconds)[int(0.9 * (len(seconds) - 1))], 3),
        "max_s": round(max(seconds), 3),
        "mean_distinct_answers": round(statistics.mean(distinct), 2),
        "seconds": [round(s, 3) for s in seconds],
    }


async def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--base-url", default="http://127.0.0.1:8083/v1")
    p.add_argument("--contract", default="models/initials-expand/job_description.json")
    p.add_argument("--test", default=harness.DEFAULT_TEST)
    p.add_argument("--rounds", type=int, default=24)
    p.add_argument("--warmup", type=int, default=3)
    p.add_argument("--only", default=None, help="comma-separated variant names")
    p.add_argument("--label", default="model")
    args = p.parse_args(argv)
    system = harness.load_contract(args.contract)["task_description"]
    rows = harness.load_rows(harness.repo_path(args.test))
    # Spread over the test set: every k-th row, so long and short sentences both appear.
    step = max(1, len(rows) // (args.rounds + args.warmup))
    picked = rows[::step][: args.rounds + args.warmup]
    llm = LlamaServer(args.base_url, "initials-expand", timeout=30.0)
    variants = {**suggest_variants(llm, system), **alt_variants(llm, system)}
    if args.only:
        variants = {k: v for k, v in variants.items() if k in args.only.split(",")}
    out: dict = {"base_url": args.base_url, "rows": [r.index for r in picked], "warmup": args.warmup}
    try:
        for name, work in variants.items():
            out[name] = await time_variant(work, picked, args.warmup)
            r = out[name]
            sys.stdout.write(f"{name:18s} median {r['median_s']:.3f} s  p90 {r['p90_s']:.3f} s  max "
                             f"{r['max_s']:.3f} s  distinct {r['mean_distinct_answers']}\n")  # fmt: skip
            sys.stdout.flush()
    finally:
        await llm.close()
    harness.RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    path = harness.RESULTS_DIR / f"speed_bench_{harness.safe_label(args.label)}.json"
    path.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    sys.stdout.write(f"Written: {path}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
