"""Score answer buttons on the 346-row test set: the built-in rules, and optionally a model.

    uv run python eval/buttons_score.py                       # rules only
    uv run python eval/buttons_score.py --base-url http://127.0.0.1:11434/v1 --model qwen3.5:4b --ollama

The model is asked exactly as the app asks it (contract prompt, 'Heard: ...', JSON mode, temperature 0) and
its answer goes through the app's own parser. A model answer the parser rejects counts as wrong here, so the
model's number is the model alone; the app would fall back to the rules for those rows.
Writes results/buttons_<label>.json (every row) and .md (the table).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from oneletter.engine import BUTTON_KINDS, load_rows, parse_buttons, rule_buttons  # noqa: E402
from oneletter.llm import LlamaServer  # noqa: E402
from oneletter.state import Buttons  # noqa: E402

DEFAULT_TEST = ROOT / "models/quick-replies/test.jsonl"
DEFAULT_CONTRACT = ROOT / "models/quick-replies/job_description.json"
RESULTS = Path(__file__).resolve().parent / "results"


def table(name: str, got: list[Buttons | None], want: list[Buttons]) -> dict:
    n = len(want)
    per = {k: [0, 0, 0] for k in BUTTON_KINDS}
    kind_ok = exact = unusable = 0
    for g, w in zip(got, want, strict=True):
        per[w.kind][0] += 1
        if g is None:
            unusable += 1
            continue
        if g.kind == w.kind:
            kind_ok += 1
            per[w.kind][1] += 1
            if g.options == w.options:
                exact += 1
                per[w.kind][2] += 1
    return {
        "name": name,
        "rows": n,
        "kind_right": kind_ok,
        "exact": exact,
        "unusable": unusable,
        "per_kind": per,
    }


def md_row(t: dict) -> str:
    n = t["rows"]
    cells = [t["name"], f"{t['kind_right'] / n:.1%}", f"{t['exact'] / n:.1%}"]
    for k in BUTTON_KINDS:
        r, kk, ex = t["per_kind"][k]
        cells.append(f"{ex / r:.1%}" if r else "-")
    cells.append(str(t["unusable"]))
    return "| " + " | ".join(cells) + " |"


async def ask_model(
    args: argparse.Namespace, heards: list[str]
) -> tuple[list[Buttons | None], list[str], list[float]]:
    system = json.loads(Path(args.contract).read_text(encoding="utf-8"))["task_description"]
    extra: dict = {"reasoning_effort": "none"} if args.ollama else {}
    if args.lora_scale is not None:
        # llama.cpp's per-request adapter scale; 0 answers as the untouched base model on the same server
        extra["lora"] = [{"id": 0, "scale": args.lora_scale}]
    model = LlamaServer(args.base_url, args.model, timeout=args.timeout, extra=extra)
    sem = asyncio.Semaphore(args.concurrency)
    raw: list[str] = [""] * len(heards)
    secs: list[float] = [0.0] * len(heards)

    async def one(i: int) -> None:
        async with sem:
            t = time.monotonic()
            try:
                raw[i] = await model.complete(
                    system,
                    f"Heard: {' '.join(heards[i].split())}",
                    temperature=0.0,
                    max_tokens=80,
                    json_mode=True,
                )
            except Exception as exc:  # noqa: BLE001 - a failed row is scored as unusable
                raw[i] = f"<error {type(exc).__name__}>"
            secs[i] = time.monotonic() - t

    try:
        await asyncio.gather(*(one(i) for i in range(len(heards))))
    finally:
        await model.close()
    return [parse_buttons(a) for a in raw], raw, secs


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--test", default=str(DEFAULT_TEST))
    p.add_argument("--contract", default=str(DEFAULT_CONTRACT))
    p.add_argument("--base-url")
    p.add_argument("--model")
    p.add_argument(
        "--ollama",
        action="store_true",
        help="send reasoning_effort=none (Ollama ignores the llama.cpp switch)",
    )
    p.add_argument(
        "--lora-scale",
        type=float,
        default=None,
        help='send "lora": [{"id": 0, "scale": S}] (llama.cpp); 0 switches the tuned adapter off per request',
    )
    p.add_argument("--timeout", type=float, default=60.0)
    p.add_argument("--concurrency", type=int, default=1)
    p.add_argument("--limit", type=int)
    p.add_argument("--label", default=None)
    args = p.parse_args(argv)

    rows = load_rows(args.test)[: args.limit]
    heards = [h for h, _ in rows]
    want = [w for _, w in rows]
    tables = [table("built-in rules", [rule_buttons(h) for h in heards], want)]
    detail: dict = {
        "test": str(Path(args.test).relative_to(ROOT)) if Path(args.test).is_relative_to(ROOT) else args.test,
        "rows": len(rows),
    }
    if args.base_url and args.model:
        got, raw, secs = asyncio.run(ask_model(args, heards))
        what = "untuned" if args.lora_scale is None else f"adapter scale {args.lora_scale:g}"
        tables.append(table(f"{args.model} ({what}, JSON mode)", got, want))
        fallback = [g if g is not None else rule_buttons(h) for g, h in zip(got, heards, strict=True)]
        tables.append(table(f"{args.model}, rules where unusable (what the app does)", fallback, want))
        detail["model"] = {
            "base_url": args.base_url,
            "model": args.model,
            "median_seconds": statistics.median(secs),
            "concurrency": args.concurrency,
            "lora_scale": args.lora_scale,
            "rows": [
                {"heard": h, "want": w.__dict__, "raw": r, "seconds": round(s, 3)}
                for h, w, r, s in zip(heards, want, raw, secs, strict=True)
            ],
        }
    detail["tables"] = tables
    header = [
        "| Answer buttons | kind right | kind and options exact | yes_no exact | choice exact | open exact |"
        " unusable |",
        "|---|---|---|---|---|---|---|",
    ]
    md = "\n".join(header + [md_row(t) for t in tables])
    if "model" in detail:
        md += f"\n\nMedian seconds per request ({args.model}): {detail['model']['median_seconds']:.2f}"
    command = "python eval/buttons_score.py " + " ".join(argv or sys.argv[1:])
    md += f"\n\nRows: {len(rows)} ({detail['test']}). Command: {command.strip()}\n"
    label = args.label or (args.model.replace(":", "-").replace("/", "-") if args.model else "rules")
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / f"buttons_{label}.json").write_text(json.dumps(detail, indent=1) + "\n", encoding="utf-8")
    (RESULTS / f"buttons_{label}.md").write_text(md, encoding="utf-8")
    sys.stdout.write(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
