"""Check a served sentence model against the test set and, optionally, the platform's own predictions.

Standard library only. Sends rows with the trained system prompt and greedy decoding (temperature 0), then
times one request alone and a burst of parallel requests.

Usage:
  python3 models/runtime/check.py [--url http://127.0.0.1:8081/v1] [--rows 30] [--parallel 8]
      [--predictions predictions.jsonl] [--grammar] [--json out.json]

--predictions is the platform's predictions.jsonl for the same model (it is downloaded with the training
results); when given, the script also counts how often the local answer equals the platform's.
--grammar sends a GBNF grammar per request (one word per typed token), as the app does.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONTRACT = HERE.parent / "initials-expand" / "job_description.json"
TEST = HERE.parent / "initials-expand" / "test.jsonl"


def grammar_for(tokens: list[str]) -> str:
    """One lower-case word per token: a letter starts its word, a longer token is literal."""
    rules = ["root ::= " + ' " " '.join(f"w{i}" for i in range(len(tokens)))]
    for i, tok in enumerate(tokens):
        rules.append(f'w{i} ::= "{tok}" rest' if len(tok) == 1 else f'w{i} ::= "{tok}"')
    rules.append("rest ::= [a-z']*")
    return "\n".join(rules)


def ask(url: str, system: str, user: str, grammar: bool, timeout: float = 60.0) -> tuple[str, float]:
    body: dict = {
        "model": "initials-expand",
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "temperature": 0,
        "max_tokens": 40,
        "cache_prompt": True,
        "chat_template_kwargs": {"enable_thinking": False},
    }
    if grammar:
        tokens = user.split("Typed:", 1)[1].split()
        body["grammar"] = grammar_for(tokens)
    if not url.startswith(("http://", "https://")):
        raise ValueError("url must be http(s)")
    req = urllib.request.Request(  # noqa: S310 (scheme checked above)
        url.rstrip("/") + "/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    start = time.perf_counter()
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (scheme checked above)
        data = json.load(resp)
    took = time.perf_counter() - start
    return data["choices"][0]["message"]["content"].strip(), took


def load_rows(path: Path, n: int) -> list[tuple[str, str]]:
    rows = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            msgs = json.loads(line)["messages"]
            user = next(m["content"] for m in msgs if m["role"] == "user")
            rows.append((user, msgs[-1]["content"]))
            if len(rows) == n:
                break
    return rows


def load_predictions(path: Path) -> dict[str, str]:
    out = {}
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            user = next(m["content"] for m in row["prompt"] if m["role"] == "user")
            out[user] = row["prediction"]["content"].strip()
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8081/v1")
    ap.add_argument("--rows", type=int, default=30)
    ap.add_argument("--parallel", type=int, default=8)
    ap.add_argument("--predictions", type=Path)
    ap.add_argument("--grammar", action="store_true")
    ap.add_argument("--json", type=Path, help="write the full result here")
    args = ap.parse_args()

    system = json.loads(CONTRACT.read_text(encoding="utf-8"))["task_description"]
    rows = load_rows(TEST, args.rows)
    preds = load_predictions(args.predictions) if args.predictions else {}

    ask(args.url, system, rows[0][0], args.grammar)  # warm the prompt cache
    results, alone = [], []
    for user, ref in rows:
        answer, took = ask(args.url, system, user, args.grammar)
        alone.append(took)
        results.append({"user": user, "reference": ref, "local": answer, "platform": preds.get(user)})

    burst = [rows[i % len(rows)][0] for i in range(args.parallel)]
    start = time.perf_counter()
    with ThreadPoolExecutor(max_workers=args.parallel) as pool:
        par = list(pool.map(lambda u: ask(args.url, system, u, args.grammar)[1], burst))
    wall = time.perf_counter() - start

    exact = sum(r["local"] == r["reference"] for r in results)
    with_pred = [r for r in results if r["platform"] is not None]
    agree = sum(r["local"] == r["platform"] for r in with_pred)
    platform_exact = sum(r["platform"] == r["reference"] for r in with_pred)
    summary = {
        "rows": len(results),
        "grammar": args.grammar,
        "exact_vs_reference": exact,
        "platform_rows": len(with_pred),
        "platform_exact_vs_reference": platform_exact,
        "agree_with_platform": agree,
        "alone_seconds_median": round(statistics.median(alone), 3),
        "alone_seconds_mean": round(statistics.mean(alone), 3),
        "parallel": args.parallel,
        "parallel_seconds_per_request_median": round(statistics.median(par), 3),
        "parallel_seconds_wall": round(wall, 3),
    }
    sys.stdout.write(json.dumps(summary, indent=2) + "\n")
    for r in results:
        if r["local"] != r["reference"]:
            sys.stdout.write(f"  ref={r['reference']!r} local={r['local']!r} platform={r['platform']!r}\n")
    if args.json:
        args.json.write_text(json.dumps({"summary": summary, "rows": results}, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
