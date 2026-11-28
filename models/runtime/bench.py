"""Speed and agreement benchmark for served sentence models (llama-server, OpenAI-compatible API).

Standard library only. Requests are shaped like the app's (oneletter/engine.py): the trained system prompt,
a GBNF grammar (one word per typed token), cache_prompt on, thinking off. One "round" is what the app sends
for one set of suggestions: one greedy completion plus N-1 sampled ones (temperature 0.8, seeds 1..N-1), all
at once. Each round uses the next test row, so the system prompt is cached and the user line is new.

Usage:
  python3 models/runtime/bench.py --url http://127.0.0.1:8084/v1 [--rounds 12] [--burst 8]
      [--compare http://127.0.0.1:8081/v1 --compare-rows 10] [--json out.json]
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import urllib.request  # noqa: E402

from check import CONTRACT, TEST, grammar_for, load_rows  # noqa: E402


def ask(url: str, system: str, user: str, temperature: float = 0.0, seed: int | None = None,
        max_tokens: int = 84, timeout: float = 120.0) -> tuple[str, float]:
    tokens = user.split("Typed:", 1)[1].split()
    body: dict = {
        "model": "initials-expand",
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": False,
        "cache_prompt": True,
        "chat_template_kwargs": {"enable_thinking": False},
        "grammar": grammar_for(tokens),
    }
    if seed is not None:
        body["seed"] = seed
    if not url.startswith(("http://", "https://")):
        raise ValueError("url must be http(s)")
    req = urllib.request.Request(  # noqa: S310 (scheme checked above)
        url.rstrip("/") + "/chat/completions", data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    start = time.perf_counter()
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
        data = json.load(resp)
    return data["choices"][0]["message"]["content"].strip(), time.perf_counter() - start


def one_round(url: str, system: str, user: str, burst: int) -> float:
    calls = [(0.0, 0)] + [(0.8, s) for s in range(1, burst)]
    start = time.perf_counter()
    with ThreadPoolExecutor(max_workers=burst) as pool:
        list(pool.map(lambda c: ask(url, system, user, c[0], c[1]), calls))
    return time.perf_counter() - start


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8081/v1")
    ap.add_argument("--rounds", type=int, default=12)
    ap.add_argument("--burst", type=int, default=8, help="completions per round (1 greedy + burst-1 sampled)")
    ap.add_argument("--compare", help="second server: compare greedy answers on --compare-rows rows")
    ap.add_argument("--compare-rows", type=int, default=10)
    ap.add_argument("--json", type=Path)
    args = ap.parse_args()

    system = json.loads(CONTRACT.read_text(encoding="utf-8"))["task_description"]
    rows = load_rows(TEST, max(args.rounds + 2, args.compare_rows))
    out: dict = {"url": args.url, "burst": args.burst, "rounds": args.rounds}

    if args.compare:
        same = []
        for user, _ref in rows[: args.compare_rows]:
            a, _ = ask(args.url, system, user)
            b, _ = ask(args.compare, system, user)
            same.append({"user": user, "a": a, "b": b, "same": a == b})
        out["compare"] = {"url": args.compare, "rows": len(same), "identical": sum(r["same"] for r in same),
                          "detail": same}

    ask(args.url, system, rows[0][0])  # warm-up: loads the system prompt into the cache
    one_round(args.url, system, rows[1][0], args.burst)
    alone = [ask(args.url, system, rows[i + 2][0])[1] for i in range(args.rounds)]
    rounds = [one_round(args.url, system, rows[i + 2][0], args.burst) for i in range(args.rounds)]
    out["alone_median_s"] = round(statistics.median(alone), 3)
    out["round_median_s"] = round(statistics.median(rounds), 3)
    out["round_min_s"] = round(min(rounds), 3)
    out["round_max_s"] = round(max(rounds), 3)
    summary = {k: v for k, v in out.items() if k != "compare"}
    if "compare" in out:
        summary["identical_greedy"] = f"{out['compare']['identical']}/{out['compare']['rows']}"
    sys.stdout.write(json.dumps(summary, indent=2) + "\n")
    if args.json:
        args.json.write_text(json.dumps(out, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
