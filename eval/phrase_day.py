"""Own sentences first, measured: the test rows replayed as a day of turns with the phrase store filling up.

    uv run python eval/phrase_day.py                       # no model: the saved suggestions and answers
    uv run python eval/phrase_day.py --ask --base-url http://127.0.0.1:8083/v1 --label 4b-fresh
                                                           # asks the tuned 4B for fresh candidates first
    uv run python eval/phrase_day.py --label 4b-fresh \
        --candidates eval/results/phrase_day_candidates_4b-fresh.json   # replays saved candidates again

Design rule 5: the user's own sentences come first, except after a heard line the model's guess does not
share; then the model's best guess is first and the sentence said before is second
(`oneletter/engine.py`, `SuggestionEngine._compose`). This script runs the engine's own `_compose` on three
replays, each with a real `PhraseStore` in memory, and the same replay once more with the heard line hidden
from `_compose` only (`heard=None`, which is the app without that rule; the model's candidates still saw it):

1. **One day.** The 198 test rows in file order. Before each turn the store is asked for sentences said
   before that fit the letters (`PhraseStore.match`); after the turn the user's sentence (the reference) is
   recorded, as the hub does when it is spoken.
2. **The next day.** The same 198 turns again, with the store holding the first day.
3. **Same letters, another question.** Each of the 30 minimal pairs
   (`models/initials-expand/context_pairs.jsonl`) in both orders: the user said one side's sentence; then
   the other side's question is heard and the same letters are typed. The store holds only the first
   sentence, so it is always wrong for the second turn.

The next day is the store's best case (the same questions, the same answers); the pairs are its worst case.

The model's candidates per turn come from a saved run. Without `--ask` they are the app's saved suggestions
(`local_score_4b-q6k-lora-vulkan_final.json`: up to three per row, the store empty) and, for the pairs, the
saved greedy answer of each side (`context_pairs_4b-tuned-vulkan.json`). The engine checks whether the
said-before sentence is among *all* the model's ranked sentences (up to seven), and the saved runs kept only
the first three, so without `--ask` the rule can only see those: that is the part that needs a model.
`--ask` asks the tuned 4B through the engine as the hub does (greedy plus six samples, and the fill request
when fewer than three came back), keeps every ranked sentence, saves them as
results/phrase_day_candidates_<label>.json and replays from them.

Key presses: a turn's presses without the store are the saved key-press simulation's
(`keypress_sim_4b-q6k-lora-vulkan_final.json`, store empty). When the store brings the user's sentence into
the three shown and the model's own candidates did not show it, the turn costs the typing plus one tap. When
the store pushes a sentence the model showed out of the three, the cost of the correction that follows is
not simulated (it needs the model); those turns are counted and keep their presses without the store, so
the saving is an upper bound for them.

Writes results/phrase_day_<label>.json and .md.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness  # noqa: E402

from oneletter import text  # noqa: E402
from oneletter.engine import SuggestionEngine  # noqa: E402
from oneletter.phrases import PhraseStore  # noqa: E402

RESULTS = harness.RESULTS_DIR
ROOT = harness.REPO_ROOT
SAVED_APP = RESULTS / "local_score_4b-q6k-lora-vulkan_final.json"
SAVED_PAIRS = RESULTS / "context_pairs_4b-tuned-vulkan.json"
SAVED_KEYS = RESULTS / "keypress_sim_4b-q6k-lora-vulkan_final.json"
PAIRS = ROOT / "models/initials-expand/context_pairs.jsonl"
K = 3


def rel(p: Path) -> str:
    p = p.resolve()
    return str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else str(p)


# ------------------------------------------------------------------ the turns


def test_turns(rows: list[harness.Row]) -> list[dict]:
    return [
        {"id": f"row {r.index}", "heard": r.heard, "tokens": r.tokens, "target": r.target, "row": r.index}
        for r in rows
    ]


def pair_turns(pairs: list[dict]) -> list[tuple[dict, list[str]]]:
    """(the turn, the sentence said before it) for both orders of every pair."""
    out = []
    for p in pairs:
        tokens = p["typed"].split()
        for said, now in (("a", "b"), ("b", "a")):
            turn = {
                "id": f"pair {p['pair']} {said}->{now}",
                "heard": p[now]["heard"],
                "tokens": tokens,
                "target": text.normalise(p[now]["want"]),
                "pair": p["pair"],
                "side": now,
            }
            out.append((turn, text.normalise(p[said]["want"])))
    return out


# ------------------------------------------------------------------ candidates


def saved_candidates(rows: list[harness.Row], pairs: list[dict]) -> dict[str, Any]:
    app = json.loads(SAVED_APP.read_text(encoding="utf-8"))["rows"]
    if [r["reference"] for r in app] != [r.sentence for r in rows]:
        raise ValueError(f"{SAVED_APP} does not hold the test rows in order")
    greedy = {p["pair"]: p for p in json.loads(SAVED_PAIRS.read_text(encoding="utf-8"))["pairs"]}
    by_side = {}
    for p in pairs:
        for side in ("a", "b"):
            answer = greedy[p["pair"]][side]["answer"]
            by_side[f"{p['pair']}{side}"] = {"ranked": [answer.split()] if answer else [], "extra": []}
    return {
        "source": f"saved runs: {rel(SAVED_APP)} (suggestions shown, up to three) and {rel(SAVED_PAIRS)} "
        "(one greedy answer per side)",
        "complete": False,
        "rows": [{"ranked": [s.split() for s in r["suggestions"]], "extra": []} for r in app],
        "pairs": by_side,
    }


async def ask_candidates(args: argparse.Namespace, rows: list[harness.Row], pairs: list[dict]) -> dict:
    """Every ranked sentence of the engine's first round, and of its fill round, per turn."""
    setup = await harness.build(args)
    engine = setup.engine
    budget = engine.suggest_budget

    async def one(heard: str | None, tokens: list[str]) -> dict:
        ranked = await engine._model_sentences(heard, tokens, budget)
        extra: list[list[str]] = []
        if len({tuple(w) for w in ranked}) < K and args.fill:
            extra = await engine._fill(heard, tokens, budget)
        return {"ranked": ranked, "extra": extra}

    try:
        jobs = [(r.heard, r.tokens) for r in rows]
        jobs += [(p[s]["heard"], p["typed"].split()) for p in pairs for s in ("a", "b")]
        got = await harness.run_all(jobs, lambda job: one(*job), args.concurrency)
    finally:
        await setup.close()
    side_keys = [f"{p['pair']}{s}" for p in pairs for s in ("a", "b")]
    return {
        "source": f"asked the model at {setup.settings['base_url']} ({setup.model}) through the engine",
        "complete": True,
        "model": setup.model,
        "settings": setup.settings,
        "run_at": harness.now(),
        "rows": got[: len(rows)],
        "pairs": dict(zip(side_keys, got[len(rows) :], strict=True)),
    }


# ------------------------------------------------------------------ the replay


def shown(found: list[list[str]], ranked: list[list[str]], extra: list[list[str]], heard: str | None) -> list:
    """What the engine's `suggest` returns for these candidates: `_compose`, then the fill round below."""
    out = SuggestionEngine._compose(found, ranked, K, heard)
    if len(out) >= K or not extra:
        return out
    filled = SuggestionEngine._compose(
        found, ranked + [w for w in extra if w not in ranked], K + len(out), heard
    )
    seen = {tuple(s.words) for s in out}
    return (out + [s for s in filled if tuple(s.words) not in seen])[:K]


def judge(turn: dict, found: list[list[str]], cand: dict) -> dict:
    target = turn["target"]
    base = [s.words for s in shown([], cand["ranked"], cand["extra"], turn["heard"])]
    rule = shown(found, cand["ranked"], cand["extra"], turn["heard"])
    plain = shown(found, cand["ranked"], cand["extra"], None)  # the app without the heard-line rule
    out = {
        "id": turn["id"],
        "heard": turn["heard"],
        "target": " ".join(target),
        "said_before": [" ".join(f) for f in found],
        "model_first": " ".join(base[0]) if base else None,
        "with_rule": [" ".join(s.words) for s in rule],
        "with_rule_first_source": rule[0].source if rule else None,
        "without_rule": [" ".join(s.words) for s in plain],
        "shown_without_store": target in base,
        "shown_with_store": target in [s.words for s in rule],
    }
    return out


def replay_day(turns: list[dict], cands: list[dict], store: PhraseStore, clock: list[float]) -> list[dict]:
    out = []
    for turn, cand in zip(turns, cands, strict=True):
        found = store.match(turn["tokens"], limit=K)
        if found:
            out.append({**judge(turn, found, cand), "row": turn["row"]})
        clock[0] += 1.0
        store.record(turn["target"], clock[0])
    return out


def replay_pairs(turns: list[tuple[dict, list[str]]], cands: dict[str, dict]) -> list[dict]:
    out = []
    for turn, said in turns:
        store = PhraseStore(":memory:")
        try:
            store.record(said, 1.0)
            found = store.match(turn["tokens"], limit=K)
        finally:
            store.close()
        if found:
            out.append(judge(turn, found, cands[f"{turn['pair']}{turn['side']}"]))
    return out


def count(turns: list[dict], n_turns: int, presses: dict[int, dict] | None = None) -> dict:
    heard = [t for t in turns if t["heard"]]
    first_phrase = [t for t in turns if t["with_rule_first_source"] == "phrase"]
    wrong_plain = [t for t in turns if t["without_rule"] and t["without_rule"][0] != t["target"]]
    out: dict[str, Any] = {
        "turns": n_turns,
        "turns_with_a_said_before_sentence": len(turns),
        "... of them after a heard line": len(heard),
        "said_before_first_with_rule": len(first_phrase),
        "said_before_first_with_rule_right": sum(t["with_rule"][0] == t["target"] for t in first_phrase),
        "said_before_first_with_rule_wrong": sum(t["with_rule"][0] != t["target"] for t in first_phrase),
        "first_right_with_rule": sum(
            bool(t["with_rule"]) and t["with_rule"][0] == t["target"] for t in turns
        ),
        "first_right_without_rule": sum(
            bool(t["without_rule"]) and t["without_rule"][0] == t["target"] for t in turns
        ),
        "without_rule_said_before_first_and_wrong": len(wrong_plain),
        "... of them the rule puts the model first": sum(
            t["with_rule_first_source"] == "model" for t in wrong_plain
        ),
        "... of them the model's first is right": sum(t["with_rule"][0] == t["target"] for t in wrong_plain),
        "rule_puts_a_right_said_before_sentence_second": sum(
            t["without_rule"][0] == t["target"] and t["with_rule"][0] != t["target"] for t in turns
        ),
        "shown_without_store": sum(t["shown_without_store"] for t in turns),
        "shown_with_store": sum(t["shown_with_store"] for t in turns),
        "store_brings_the_sentence_into_view": sum(
            t["shown_with_store"] and not t["shown_without_store"] for t in turns
        ),
        "store_pushes_the_sentence_out_of_view": sum(
            t["shown_without_store"] and not t["shown_with_store"] for t in turns
        ),
    }
    if presses is not None:
        saved = 0
        helped = 0
        for t in turns:
            if t["shown_with_store"] and not t["shown_without_store"]:
                sim = presses[t["row"]]
                cost = sim["steps"][0]["presses"] + 1  # the letters as typed, then one tap on the sentence
                saved += max(0, sim["presses"] - cost)
                helped += 1
        before = sum(p["presses"] for p in presses.values())
        out["presses_without_store"] = before
        out["presses_saved_when_the_store_helps"] = saved
        out["presses_saved_per_helped_turn"] = round(saved / helped, 2) if helped else None
        out["presses_per_sentence_without_store"] = round(before / len(presses), 2)
        out["presses_per_sentence_with_store"] = round((before - saved) / len(presses), 2)
    return out


def run(cands: dict) -> dict:
    rows = harness.load_rows(ROOT / harness.DEFAULT_TEST)
    pairs = [json.loads(line) for line in PAIRS.read_text(encoding="utf-8").splitlines() if line.strip()]
    keys = json.loads(SAVED_KEYS.read_text(encoding="utf-8"))["rows"]
    presses = {r["index"]: r for r in keys}
    if sorted(presses) != [r.index for r in rows]:
        raise ValueError(f"{SAVED_KEYS} does not hold the test rows")
    turns = test_turns(rows)
    store = PhraseStore(":memory:")
    clock = [0.0]
    try:
        day1 = replay_day(turns, cands["rows"], store, clock)
        day2 = replay_day(turns, cands["rows"], store, clock)
    finally:
        store.close()
    pair = replay_pairs(pair_turns(pairs), cands["pairs"])
    return {
        "candidates": cands["source"],
        "candidates_complete": cands["complete"],
        "key_presses_from": rel(SAVED_KEYS),
        "summary": {
            "one day": count(day1, len(turns), presses),
            "the next day": count(day2, len(turns), presses),
            "same letters, another question": count(pair, 2 * len(pairs)),
        },
        "turns": {"one day": day1, "the next day": day2, "same letters, another question": pair},
    }


# ------------------------------------------------------------------ report

LINES = (
    ("turns_with_a_said_before_sentence", "Turns where the store holds a sentence that fits the letters"),
    ("... of them after a heard line", "... of them after a heard line"),
    ("said_before_first_with_rule", "A said-before sentence takes first place (the app, with the rule)"),
    ("said_before_first_with_rule_right", "... and it is the sentence the user wants"),
    ("said_before_first_with_rule_wrong", "... and it is not"),
    (
        "without_rule_said_before_first_and_wrong",
        "Without the heard-line rule: a said-before sentence first and wrong",
    ),
    ("... of them the rule puts the model first", "... of them the rule puts the model's guess first"),
    ("... of them the model's first is right", "... and that guess is right"),
    (
        "rule_puts_a_right_said_before_sentence_second",
        "The rule moves a right said-before sentence to second",
    ),
    ("first_right_with_rule", "First suggestion right, with the rule"),
    ("first_right_without_rule", "First suggestion right, without the rule"),
    ("shown_without_store", "The wanted sentence among the three, store empty"),
    ("shown_with_store", "The wanted sentence among the three, with the store"),
    ("store_brings_the_sentence_into_view", "The store brings it into the three"),
    ("store_pushes_the_sentence_out_of_view", "The store pushes it out of the three"),
    ("presses_saved_when_the_store_helps", "Key presses saved on those turns (all turns of the replay)"),
    ("presses_saved_per_helped_turn", "... per turn the store helps"),
    ("presses_per_sentence_without_store", "Key presses per sentence, store empty (saved simulation)"),
    ("presses_per_sentence_with_store", "Key presses per sentence, with the store"),
)


def markdown(result: dict, command: str) -> str:
    s = result["summary"]
    names = list(s)
    lines = [
        "# Own sentences first: a day of turns with the phrase store filling up",
        "",
        f"- Candidates: {result['candidates']}",
        f"- Every ranked model sentence kept: {'yes' if result['candidates_complete'] else 'no, see below'}",
        f"- Key presses without the store: `{result['key_presses_from']}`",
        f"- Command: `{command}`",
        "",
        "| | " + " | ".join(f"{n} ({s[n]['turns']} turns)" for n in names) + " |",
        "|---" * (len(names) + 1) + "|",
    ]
    for key, label in LINES:
        cells = [str(s[n][key]) if key in s[n] and s[n][key] is not None else "-" for n in names]
        lines.append(f"| {label} | " + " | ".join(cells) + " |")
    if not result["candidates_complete"]:
        lines += [
            "",
            "The saved runs kept only the sentences shown (up to three per row, one greedy answer per pair "
            "side), not every sentence the model ranked. The engine lets a said-before sentence lead when "
            "the model also wrote it anywhere in its ranked list (up to seven), so with these candidates the "
            "rule sees fewer of the model's sentences than in the app, and the count of said-before "
            "sentences in first place is a lower bound. `--ask` makes the full lists.",
        ]
    lines += ["", "Every turn with a said-before sentence is in the JSON file, with what was shown.", ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    harness.add_common_args(p)
    p.add_argument("--ask", action="store_true", help="ask the model for fresh candidates (needs --base-url)")
    p.add_argument("--candidates", default=None, help="a saved results/phrase_day_candidates_<label>.json")
    p.set_defaults(concurrency=1, fill=True)
    args = p.parse_args(argv)
    harness.setup_logging(args.verbose)
    rows = harness.load_rows(ROOT / harness.DEFAULT_TEST)
    pairs = [json.loads(line) for line in PAIRS.read_text(encoding="utf-8").splitlines() if line.strip()]
    label = args.label or "saved"
    if args.ask:
        if not (args.base_url or args.fake):
            p.error("--ask needs --base-url (or --fake for a dry run)")
        cands = asyncio.run(ask_candidates(args, rows, pairs))
        path = RESULTS / f"phrase_day_candidates_{harness.safe_label(label)}.json"
        path.write_text(json.dumps(cands, indent=1) + "\n", encoding="utf-8")
    elif args.candidates:
        cands = json.loads(harness.repo_path(args.candidates).read_text(encoding="utf-8"))
    else:
        cands = saved_candidates(rows, pairs)
    result = run(cands)
    command = ("python eval/phrase_day.py " + " ".join(argv if argv is not None else sys.argv[1:])).strip()
    result["command"] = command
    md = markdown(result, command)
    harness.write_results("phrase_day", label, result, md)
    sys.stdout.write(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
