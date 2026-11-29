"""Score a served sentence model on the 198 test rows the way the app asks it, with baseline switches.

    uv run python eval/sentence_baselines.py --label 4b-tuned-vulkan_app-grammar
    uv run python eval/sentence_baselines.py --lora-scale 0 --label 4b-untouched-vulkan_app-grammar
    uv run python eval/sentence_baselines.py --lora-scale 0 --few-shot eval/fewshot_initials-expand.json \
        --label 4b-untouched-vulkan_app-grammar_fewshot4
    uv run python eval/sentence_baselines.py --heard-nothing --label 4b-tuned-vulkan_app-grammar_heard-nothing

Every request is the app's: the contract's task_description as the system prompt, the trained
'Heard: ...\nTyped: ...' line, the app's own GBNF grammar (`oneletter.llm.build_grammar`, one word per typed
token), greedy decoding (temperature 0), thinking off. One request at a time, never in parallel.

--lora-scale S   sends llama.cpp's per-request adapter field `"lora": [{"id": 0, "scale": S}]`; 0 switches the
                 tuned adapter off for that request, so the same server answers as the untouched base model.
--few-shot FILE  puts worked examples (rows of the training file, in the training format) before the test row
                 as earlier user/assistant turns.
--heard-nothing  replaces every Heard line with '(nothing)': what the model writes from the letters alone.
--no-grammar     sends no grammar, so the grammar's own share can be read off on the same server.

Exact = the answer equals the reference sentence, character for character (as models/runtime/check.py counts).
Writes results/sentences_<label>.json (summary and every row) and .md.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from oneletter.llm import build_grammar  # noqa: E402

CONTRACT = ROOT / "models/initials-expand/job_description.json"
TEST = ROOT / "models/initials-expand/test.jsonl"
RESULTS = Path(__file__).resolve().parent / "results"
NOTHING = "(nothing)"


def load_rows(path: Path) -> list[tuple[str, str]]:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            msgs = json.loads(line)["messages"]
            user = next(m["content"] for m in msgs if m["role"] == "user")
            rows.append((user, next(m["content"] for m in msgs if m["role"] == "assistant").strip()))
    return rows


def split_user(user: str) -> tuple[str, list[str]]:
    """('heard text', ['typed', 'tokens']) of a trained input line."""
    heard_line, typed_line = user.split("\n", 1)
    return heard_line.removeprefix("Heard:").strip(), typed_line.removeprefix("Typed:").split()


def with_nothing_heard(user: str) -> str:
    _, tokens = split_user(user)
    return f"Heard: {NOTHING}\nTyped: {' '.join(tokens)}"


def request_body(
    system: str, user: str, shots: list[dict], lora_scale: float | None, grammar: bool = True
) -> dict:
    _, tokens = split_user(user)
    messages = [{"role": "system", "content": system}]
    for shot in shots:
        messages += [
            {"role": "user", "content": shot["user"]},
            {"role": "assistant", "content": shot["answer"]},
        ]
    messages.append({"role": "user", "content": user})
    body: dict = {
        "model": "initials-expand",
        "messages": messages,
        "temperature": 0,
        "max_tokens": 40,
        "cache_prompt": True,
        "chat_template_kwargs": {"enable_thinking": False},
    }
    if grammar:
        body["grammar"] = build_grammar(tokens)
    if lora_scale is not None:
        body["lora"] = [{"id": 0, "scale": lora_scale}]
    return body


def ask(url: str, body: dict, timeout: float = 60.0) -> tuple[str, float]:
    if not url.startswith(("http://127.0.0.1", "http://localhost")):
        raise ValueError("only a model server on this machine")
    req = urllib.request.Request(  # noqa: S310 (scheme checked above)
        url.rstrip("/") + "/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    start = time.perf_counter()
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (scheme checked above)
        data = json.load(resp)
    return data["choices"][0]["message"]["content"].strip(), time.perf_counter() - start


def summarise(rows: list[dict]) -> dict:
    heard = [r for r in rows if r["heard_in_test"] != NOTHING]
    exact = sum(r["exact"] for r in rows)
    exact_heard = sum(r["exact"] for r in heard)
    return {
        "rows": len(rows),
        "exact": exact,
        "exact_pct": round(100 * exact / len(rows), 1),
        "rows_with_heard": len(heard),
        "exact_rows_with_heard": exact_heard,
        "exact_rows_with_heard_pct": round(100 * exact_heard / len(heard), 1) if heard else None,
        "rows_nothing_heard": len(rows) - len(heard),
        "exact_rows_nothing_heard": exact - exact_heard,
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--url", default="http://127.0.0.1:8083/v1")
    p.add_argument("--lora-scale", type=float, default=None)
    p.add_argument("--few-shot", type=Path, default=None)
    p.add_argument("--heard-nothing", action="store_true")
    p.add_argument(
        "--no-grammar", action="store_true", help="send no grammar (free text, as on the platform)"
    )
    p.add_argument("--limit", type=int, default=None)
    p.add_argument("--test", type=Path, default=TEST, help="test set inside the repo (default: test v1)")
    p.add_argument("--label", required=True)
    args = p.parse_args(argv)

    test = args.test.resolve()
    system = json.loads(CONTRACT.read_text(encoding="utf-8"))["task_description"]
    shots = json.loads(args.few_shot.read_text(encoding="utf-8"))["examples"] if args.few_shot else []
    rows = load_rows(test)[: args.limit]
    out, secs = [], []
    for user, ref in rows:
        heard, _ = split_user(user)
        sent = with_nothing_heard(user) if args.heard_nothing else user
        answer, took = ask(args.url, request_body(system, sent, shots, args.lora_scale, not args.no_grammar))
        secs.append(took)
        out.append(
            {"user": sent, "heard_in_test": heard, "reference": ref, "answer": answer, "exact": answer == ref}
        )
    summary = summarise(out)
    summary["median_seconds"] = round(statistics.median(secs), 3)
    setup = {
        "server": "llama.cpp llama-server (Vulkan), Qwen3.5-4B Q6_K with the tuned adapter loaded",
        "lora_scale": args.lora_scale,
        "adapter": "off for every request"
        if args.lora_scale == 0
        else "on (server default)"
        if args.lora_scale is None
        else f"scale {args.lora_scale}",
        "grammar": "none" if args.no_grammar else "oneletter.llm.build_grammar (the app's)",
        "system_prompt": "models/initials-expand/job_description.json task_description",
        "decoding": "temperature 0, thinking off, max_tokens 40, one request at a time",
        "few_shot": str(args.few_shot.resolve().relative_to(ROOT)) if args.few_shot else None,
        "few_shot_examples": len(shots),
        "heard": "replaced by (nothing)" if args.heard_nothing else "as in the test row",
        "test": str(test.relative_to(ROOT)),
    }
    RESULTS.mkdir(exist_ok=True)
    base = RESULTS / f"sentences_{args.label}"
    base.with_suffix(".json").write_text(
        json.dumps({"setup": setup, "summary": summary, "rows": out}, indent=1) + "\n", encoding="utf-8"
    )
    lines = [
        f"# Sentences, {args.label}",
        "",
        "| rows | exact | exact % | rows with a heard line | exact there | exact % there | median s |",
        "|---|---|---|---|---|---|---|",
        f"| {summary['rows']} | {summary['exact']} | {summary['exact_pct']} | {summary['rows_with_heard']} | "
        f"{summary['exact_rows_with_heard']} | {summary['exact_rows_with_heard_pct']} | "
        f"{summary['median_seconds']} |",
        "",
        "Setup: " + "; ".join(f"{k}: {v}" for k, v in setup.items()),
        "",
        "Command: python eval/sentence_baselines.py " + " ".join(argv if argv is not None else sys.argv[1:]),
        "",
    ]
    base.with_suffix(".md").write_text("\n".join(lines), encoding="utf-8")
    sys.stdout.write(json.dumps(summary) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
