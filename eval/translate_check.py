"""Live translation, both directions, through the app's own code. Nobody judges the texts: the file keeps
every text and every time, and a reference written by hand beside each one, for a reader to compare.

    uv run python eval/translate_check.py hear --server http://127.0.0.1:8086 --label small-q5_1-cpu
    uv run python eval/translate_check.py reply --url http://127.0.0.1:8083/v1 --label 4b-untouched-vulkan

hear   the ten German questions of eval/translate_set.json, synthesised with espeak-ng's German voice into
       16 kHz WAV files (written to a temporary folder, never played), each sent through `stt.Listener` with
       the translation fields, exactly as the hub does: first the English (Whisper's translate task), then
       the speaker's own words. Times are per request, wall clock.
reply  the ten English replies of the same file through `translate.Translator` (the untouched base model:
       the sentence server with the tuned adapter off for each request, the app's prompt and checks), one
       request at a time. A reply that fails the checks is recorded as null: the app would speak the English.

Synthesised speech is not a person speaking in a room: the hearing times and texts are for that input only.
Writes results/translate_<hear|reply>_<label>.json and .md.
"""

from __future__ import annotations

import argparse
import array
import asyncio
import json
import statistics
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from oneletter import config, translate  # noqa: E402
from oneletter.stt import Listener  # noqa: E402

SET = ROOT / "eval" / "translate_set.json"
RESULTS = ROOT / "eval" / "results"
RATE = 16000


def synth(text: str, lang: str, out: Path) -> bytes:
    """espeak-ng's voice for `lang` into a WAV, resampled to 16 kHz mono 16-bit (linear interpolation)."""
    raw = out.with_suffix(".raw.wav")
    subprocess.run(["espeak-ng", "-v", lang, "-w", str(raw), text], check=True, timeout=30)  # noqa: S603, S607
    with wave.open(str(raw), "rb") as w:
        rate, data = w.getframerate(), w.readframes(w.getnframes())
    src = array.array("h", data)
    n = int(len(src) * RATE / rate)
    dst = array.array("h", bytes(2 * n))
    for i in range(n):
        x = i * rate / RATE
        j = int(x)
        k = min(j + 1, len(src) - 1)
        dst[i] = int(src[j] + (src[k] - src[j]) * (x - j))
    pcm = dst.tobytes()
    with wave.open(str(out), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm)
    raw.unlink(missing_ok=True)
    return pcm


async def hear(args: argparse.Namespace, items: list[dict], lang: str) -> list[dict]:
    async def on_utterance(text: str, ended_at: float) -> None:
        return None

    english, original = translate.listener_fields(lang)
    cfg = config.load(None)
    cfg.stt.transcribe = ["false"]  # never the per-utterance command: the server or nothing
    listener = Listener(
        cfg, on_utterance, server=args.server, fields=english, original=original,
    )  # fmt: skip
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        try:
            for i, item in enumerate(items):
                pcm = synth(item["de"], lang, Path(tmp) / f"q{i:02d}.wav")
                t0 = time.perf_counter()
                english_text = await listener.server.transcribe(pcm)  # type: ignore[union-attr]
                t1 = time.perf_counter()
                own_text = await listener.original.transcribe(pcm)  # type: ignore[union-attr]
                t2 = time.perf_counter()
                rows.append({
                    "de_spoken": item["de"],
                    "en_reference_by_hand": item["en"],
                    "en_from_whisper": english_text,
                    "de_from_whisper": own_text,
                    "audio_seconds": round(len(pcm) / 2 / RATE, 2),
                    "english_seconds": round(t1 - t0, 3),
                    "own_words_seconds": round(t2 - t1, 3),
                })  # fmt: skip
        finally:
            await listener.stop()
    return rows


async def reply(args: argparse.Namespace, items: list[dict], lang: str) -> list[dict]:
    cfg = config.from_dict({"translate": {"other": lang, "base_url": args.url, "timeout": 30.0}})
    llm = translate.build_llm(cfg)
    llm.timeout = 30.0
    rows = []
    try:
        for item in items:
            t0 = time.perf_counter()
            raw = await llm.complete(translate.system_prompt(lang), item["reply_en"], temperature=0.0,
                                     max_tokens=translate.MAX_TOKENS)  # fmt: skip
            took = time.perf_counter() - t0
            rows.append({
                "en": item["reply_en"],
                "de_reference_by_hand": item["reply_de"],
                "model_answer": raw,
                "after_checks": translate.check(item["reply_en"], raw, lang),
                "seconds": round(took, 3),
            })  # fmt: skip
    finally:
        await llm.close()
    return rows


async def overlap(args: argparse.Namespace, items: list[dict], lang: str) -> list[dict]:
    """The tuned sentence request the app sends for each reply's letters, timed alone and then sent together
    with one translation request (adapter off) to the same server, as happens when options are translated
    ahead while the user types."""
    from oneletter.llm import LlamaServer, build_grammar
    from oneletter.text import initials, normalise, user_message

    contract = json.loads((ROOT / "models" / "initials-expand" / "job_description.json").read_text())
    system = contract["task_description"]
    tuned = LlamaServer(args.url, "initials-expand", timeout=30.0)
    cfg = config.from_dict({"translate": {"other": lang, "base_url": args.url, "timeout": 30.0}})
    off = translate.build_llm(cfg)
    off.timeout = 30.0
    rows = []

    async def ask_tuned(user: str, grammar: str) -> tuple[str, float]:
        t0 = time.perf_counter()
        out = await tuned.complete(system, user, grammar=grammar, temperature=0.0, max_tokens=40)
        return out, time.perf_counter() - t0

    try:
        for item in items:
            tokens = initials(normalise(item["reply_en"]))
            user, grammar = user_message(item["en"], tokens), build_grammar(tokens)
            await ask_tuned(user, grammar)  # warm: the prompt is now cached, as in the app
            alone_text, alone = await ask_tuned(user, grammar)
            prompt = translate.system_prompt(lang)
            ask_off = off.complete(prompt, item["reply_en"], temperature=0.0, max_tokens=translate.MAX_TOKENS)
            other = asyncio.ensure_future(ask_off)
            await asyncio.sleep(0.01)  # the translation reaches the server first
            together_text, together = await ask_tuned(user, grammar)
            await other
            rows.append({
                "heard": item["en"], "typed": " ".join(tokens), "tuned_alone": alone_text,
                "tuned_with_translation": together_text, "alone_seconds": round(alone, 3),
                "with_translation_seconds": round(together, 3), "seconds": round(together, 3),
            })  # fmt: skip
    finally:
        await tuned.close()
        await off.close()
    return rows


def write(kind: str, label: str, meta: dict, rows: list[dict]) -> Path:
    RESULTS.mkdir(exist_ok=True)
    times = [r["seconds"] if "seconds" in r else r["english_seconds"] for r in rows]
    summary = {"rows": len(rows), "median_seconds": round(statistics.median(times), 3) if times else None,
               "max_seconds": max(times) if times else None, "judged": "by nobody"}  # fmt: skip
    if kind == "overlap":
        summary["median_alone_seconds"] = round(statistics.median(r["alone_seconds"] for r in rows), 3)
        summary["same_text"] = sum(r["tuned_alone"] == r["tuned_with_translation"] for r in rows)
    elif kind == "reply":
        summary["failed_checks"] = sum(r["after_checks"] is None for r in rows)
    else:
        own = [r["own_words_seconds"] for r in rows]
        summary["median_own_words_seconds"] = round(statistics.median(own), 3)
    out = RESULTS / f"translate_{kind}_{label}.json"
    body = {**meta, "summary": summary, "rows": rows}
    out.write_text(json.dumps(body, ensure_ascii=False, indent=1) + "\n")
    md = [
        f"# Live translation, {kind}: {label}",
        "",
        f"Written by `eval/translate_check.py {kind}`.",
        "The texts are judged by nobody: compare them yourself.",
        "",
        "```",
        json.dumps(summary),
        "```",
        "",
    ]
    if kind == "hear":
        md += ["| spoken (German, espeak-ng) | Whisper's English | by hand | Whisper's German | s English |",
               "|---|---|---|---|---|"]  # fmt: skip
        md += [f"| {r['de_spoken']} | {r['en_from_whisper']} | {r['en_reference_by_hand']} | "
               f"{r['de_from_whisper']} | {r['english_seconds']} |" for r in rows]  # fmt: skip
    elif kind == "overlap":
        md += [
            "| heard | typed | tuned alone | s alone | tuned next to a translation | s |",
            "|---|---|---|---|---|---|",
        ]
        for r in rows:
            md.append(f"| {r['heard']} | {r['typed']} | {r['tuned_alone']} | {r['alone_seconds']} | "
                      f"{r['tuned_with_translation']} | {r['with_translation_seconds']} |")  # fmt: skip
    else:
        md += ["| English | model's German | after the checks | by hand | s |", "|---|---|---|---|---|"]
        md += [f"| {r['en']} | {r['model_answer']} | {r['after_checks']} | {r['de_reference_by_hand']} | "
               f"{r['seconds']} |" for r in rows]  # fmt: skip
    out.with_suffix(".md").write_text("\n".join(md) + "\n")
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("kind", choices=["hear", "reply", "overlap"])
    p.add_argument("--server", default="http://127.0.0.1:8086")
    p.add_argument("--url", default="http://127.0.0.1:8083/v1")
    p.add_argument("--label", required=True)
    p.add_argument("--note", default="", help="where it ran, e.g. 'CPU, 4 threads, ggml-small-q5_1.bin'")
    args = p.parse_args(argv)
    data = json.loads(SET.read_text())
    lang, items = data["lang"], data["items"]
    started = time.strftime("%Y-%m-%d %H:%M:%S %z")
    run = {"hear": hear, "reply": reply, "overlap": overlap}[args.kind]
    rows = asyncio.run(run(args, items, lang))
    meta = {"kind": args.kind, "label": args.label, "started": started, "note": args.note, "lang": lang,
            "server": args.server if args.kind == "hear" else args.url}  # fmt: skip
    print(write(args.kind, args.label, meta, rows))  # noqa: T201
    return 0


if __name__ == "__main__":
    sys.exit(main())
