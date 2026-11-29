"""Drive a running hub through one whole conversation over its WebSocket, checking the state at every step.

    uv run python -m oneletter --fake-llm --no-mic --no-voice --port 8790 &
    uv run python tools/demo_drive.py --port 8790

It plays the other person (the `heard` action), types letters, corrects a word, speaks, uses a quick reply,
moves the focus with `nav` the way the glasses would, and answers a how-many question with one `pad` press
the way the Flipper Zero would (and checks that a bounce of that key does not answer twice). With the answer
tree on (`[tree] enabled = true`) it plays the tree's conversation instead (tree_conversation). Every step
waits for the state it expects and fails loudly if it does not come. It prints the time from the last key
press to the suggestions.
Exit code 0 means every check passed.

    uv run python tools/demo_drive.py --port 8790 --timing 10

plays the same conversation ten times and prints, for each key of the hub's own `state.timing`
(suggest_ms, alternatives_ms, buttons_ms, speak_ms, glasses_ms, heard_ms), the median and the slowest value
it reported. Every new value the hub sends counts once.

    uv run python tools/demo_drive.py --port 8790 --timing 10 --json timing.json

also writes every reported value, the median and the slowest of each key, demo_drive's own step times and the
services the hub reported, as JSON (for a result file under eval/results/).

    uv run python tools/demo_drive.py --port 8790 --watch 90 --json heard.json

drives nothing: it only collects the timing values the hub reports for 90 seconds, for example heard_ms while
the listener is fed (by the microphone, or by a capture command that plays a file at real-time speed).
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import statistics
import sys
import time
from collections.abc import Callable
from pathlib import Path

import aiohttp

State = dict
TIMING_KEYS = ("suggest_ms", "alternatives_ms", "buttons_ms", "speak_ms", "glasses_ms", "heard_ms")
# Set by the hub in the same change that puts the result into the state, so the frame where the result first
# shows carries the fresh value; the others are counted whenever they change.
AT_RESULT = ("suggest_ms", "alternatives_ms", "buttons_ms")


class Failed(Exception):
    pass


class Drive:
    def __init__(self, ws: aiohttp.ClientWebSocketResponse, timeout: float) -> None:
        self.ws = ws
        self.timeout = timeout
        self.state: State = {}
        self.hello: dict = {}
        self.timings: list[tuple[str, float]] = []
        self.start_sentences = 0
        self.reported: dict[str, list[int]] = {k: [] for k in TIMING_KEYS}  # the hub's state.timing
        self._last_timing: dict[str, object] | None = None
        self.pace = False  # --timing: choose only while nothing is playing, so speak_ms is not queue time
        self.watching = False  # --watch: nothing is driven, so every key counts whenever it changes

    async def quiet(self) -> None:
        if self.pace and self.state.get("speaking"):
            await self.until("the voice is quiet", lambda s: s["speaking"] is None, 30.0)

    def take(self, key: str) -> None:
        """Record state.timing[key] from the frame where its result first showed."""
        value = (self.state.get("timing") or {}).get(key)
        if isinstance(value, int):
            self.reported[key].append(value)

    def note_timing(self, s: State) -> None:
        """Keep each new value of the keys not tied to a result; values present on connect are older work."""
        timing = s.get("timing")
        if not isinstance(timing, dict):
            return
        if self._last_timing is not None:
            for key in TIMING_KEYS:
                if key in AT_RESULT and not self.watching:
                    continue
                value = timing.get(key)
                if isinstance(value, int) and value != self._last_timing.get(key):
                    self.reported[key].append(value)
        self._last_timing = dict(timing)

    async def send(self, action: dict) -> None:
        await self.ws.send_str(json.dumps(action))

    async def until(self, what: str, ok: Callable[[State], bool], timeout: float | None = None) -> State:
        """Read frames until a state passes `ok`; fail after the timeout."""
        deadline = time.monotonic() + (timeout or self.timeout)
        if self.state and ok(self.state):
            return self.state
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                raise Failed(
                    f"{what}: not seen within {timeout or self.timeout:.1f} s; last state:\n"
                    + json.dumps(brief(self.state), indent=1)
                )
            try:
                msg = await asyncio.wait_for(self.ws.receive(), left)
            except TimeoutError:
                continue
            if msg.type != aiohttp.WSMsgType.TEXT:
                raise Failed(f"{what}: socket closed ({msg.type})")
            data = json.loads(msg.data)
            if data["type"] == "hello":
                self.hello = data
            elif data["type"] == "error":
                raise Failed(f"{what}: hub said error: {data['message']}")
            elif data["type"] == "state":
                self.state = data["state"]
                self.note_timing(self.state)
                if ok(self.state):
                    return self.state

    async def act(
        self, action: dict, what: str, ok: Callable[[State], bool], timeout: float | None = None
    ) -> State:
        before = self.state.get("version")
        started = time.monotonic()
        await self.send(action)
        # A state that passes `ok` before the action is not proof; wait for at least one new frame first.
        self.state = {}
        s = await self.until(what, ok, timeout)
        secs = time.monotonic() - started
        show(action, s, secs, before)
        return s


def brief(s: State) -> dict:
    if not s:
        return {}
    alt = s.get("alternatives")
    return {
        "version": s.get("version"),
        "heard": (s.get("heard") or {}).get("text"),
        "buttons": s.get("buttons"),
        "typed": s.get("typed"),
        "pending": s.get("pending"),
        "suggestions": [
            g["text"] + (" [said before]" if g["source"] == "phrase" else "") for g in s["suggestions"]
        ],
        "alternatives": alt
        and {
            "suggestion": alt["suggestion"],
            "word": alt["word"],
            "options": alt["options"],
            "pending": alt["pending"],
        },
        "focus": s.get("focus"),
        "speaking": s.get("speaking"),
        "glasses": s.get("glasses", {}).get("lines"),
    }


def show(action: dict, s: State, secs: float, before: int | None) -> None:
    b = brief(s)
    out = [f"-> {json.dumps(action)}  ({secs * 1000:.0f} ms, v{before} -> v{b['version']})"]
    for key in ("heard", "buttons", "typed", "suggestions", "alternatives", "focus", "speaking"):
        if b[key] not in (None, [], ""):
            out.append(f"     {key}: {b[key]}")
    out.append("     glasses: " + " | ".join(b["glasses"] or []))
    print("\n".join(out), flush=True)  # noqa: T201 - this is a command-line tool


def need(cond: bool, what: str) -> None:
    if not cond:
        raise Failed(what)


def glasses_show(s: State, fragment: str) -> bool:
    return any(fragment in line for line in s["glasses"]["lines"])


def ready(s: State) -> bool:
    """Suggestions computed for what is typed now."""
    return bool(s["typed"]) and not s["pending"] and bool(s["suggestions"])


SUGAR = "How many spoons of sugar would you like?"
SUGAR_OPTIONS = ["one", "none", "two", "three", "four"]  # oneletter.engine.scale_buttons, in pad order


async def five_way(d: Drive) -> None:
    s = await d.act({"type": "heard", "text": SUGAR}, "five-way answers", lambda s: s["buttons"] is not None)
    d.take("buttons_ms")
    b = s["buttons"]
    if b["kind"] == "scale":
        need(b["options"] == SUGAR_OPTIONS, f"how-many options wrong: {b['options']}")
        need(b["pad"] == ["ok", "left", "right", "up", "down"], f"pad wrong: {b['pad']}")
        key, said = "left", "None"
    else:  # the answer-buttons model gave one of its own kinds: OK still says the first, most likely option
        print(f"note: the how-many question got {b} (not a failure)", flush=True)  # noqa: T201
        need(bool(b["pad"]), f"no pad for {b}")
        key, said = "ok", b["options"][0][:1].upper() + b["options"][0][1:]
    need(s["focus"] == {"row": "buttons", "index": 0}, f"focus not on the centre answer: {s['focus']}")
    await d.quiet()
    sentences = s["stats"]["sentences"]
    await d.send({"type": "pad", "dir": key})
    await d.send({"type": "pad", "dir": key})  # the same key bouncing, well within state.PAD_GUARD
    d.state = {}
    s = await d.until("five-way answer spoken", lambda s: s["stats"]["sentences"] > sentences)
    show({"type": "pad", "dir": key}, s, 0.0, None)
    need(s["history"][-1]["text"] == said, f"spoken {s['history'][-1]['text']!r}, wanted {said!r}")
    await asyncio.sleep(0.3)
    await d.send({"type": "nav", "dir": "back"})  # a harmless action, to get a fresh state frame
    d.state = {}
    s = await d.until("state after the bounce", lambda s: True)
    need(s["stats"]["sentences"] == sentences + 1, "the bounced key answered twice")
    await d.quiet()


def spoken(s: State) -> list[str]:
    return [t["text"] for t in s["history"] if t["who"] == "me"]


async def tree_conversation(d: Drive) -> None:
    """With [tree] enabled: the answer tree (oneletter/tree.py). Level one, a category opened with one press
    that says nothing, a second-level answer with the second press, a bounce after opening that must not say
    the centre, Back, the counter for a how-many question, and the glasses' taps (nav) on a category."""
    s = d.state
    if s["typed"]:  # left by an earlier run or a person: start from nothing typed
        s = await d.act({"type": "clear"}, "cleared", lambda s: s["typed"] == [])
    if s["tree"]["level"] == 2:  # a category left open: Back
        await asyncio.sleep(0.6)
        s = await d.act({"type": "nav", "dir": "back"}, "level one", lambda s: s["tree"]["level"] == 1)
    tree = s["tree"]
    need(s["buttons"] is not None and "open" in tree["slots"], f"no tree at the start: {brief(s)}")
    if s["heard"] is None:
        board_ok = tree["slots"][0] == "say" and tree["slots"].count("open") == 4
        need(board_ok, f"phrase board slots wrong: {tree['slots']}")
    sentences, taps = s["stats"]["sentences"], s["stats"]["taps"]

    # 1. A yes-or-no question: Yes and No stay one press away; "Yes >" opens fuller yes answers.
    s = await d.act(
        {"type": "heard", "text": "Do you want sugar in your coffee?"},
        "tree level one for a yes-or-no question",
        lambda s: s["buttons"] is not None and s["buttons"]["kind"] != "phrases",
    )
    b, tree = s["buttons"], s["tree"]
    if b["kind"] == "yes_no":
        o = b["options"]
        need(o[0] == "Yes" and o[2] == "No", f"one-press Yes / No moved: {o}")
        need(o[3] == "Yes >" and o[1] == "No >", f"no Yes / No categories: {o}")
    else:
        print(f"note: the yes-or-no question got {b} (not a failure)", flush=True)  # noqa: T201
    up = b["options"][b["pad"].index("up")]
    need(tree["slots"][b["pad"].index("up")] == "open", f"up is not a category: {tree}")
    await d.quiet()
    s = await d.act({"type": "pad", "dir": "up"}, f"open {up!r}", lambda s: s["tree"]["level"] == 2)
    need(len(spoken(s)) == sentences, "opening a category said something")
    need(s["focus"] == {"row": "buttons", "index": 0}, f"focus not on the centre of level two: {s['focus']}")
    await d.send({"type": "pad", "dir": "ok"})  # a bounce right after opening: must be ignored
    await asyncio.sleep(0.6)  # past state.PAD_GUARD
    level_two = s["buttons"]
    want = level_two["options"][level_two["pad"].index("right")] if "right" in level_two["pad"] else None
    key = "right" if want else "ok"
    want = want or level_two["options"][0]
    d.state = {}
    s = await d.act({"type": "pad", "dir": key}, "second-level answer", lambda s: len(spoken(s)) > sentences)
    need(len(spoken(s)) == sentences + 1, "the bounce after opening said the centre")
    need(spoken(s)[-1].rstrip(".?!") == want.rstrip(".?!"), f"spoken {spoken(s)[-1]!r}, wanted {want!r}")
    need(s["stats"]["taps"] == taps + 2, f"two presses not counted as two: {s['stats']}")
    need(s["tree"]["level"] == 1, "not back on level one after the answer")

    # 2. The glasses' taps: left temple (nav right) walks to a category, right temple (nav ok) opens it,
    #    a double tap (nav back) returns. Nothing is said.
    await d.quiet()
    s = await d.act({"type": "nav", "dir": "right"}, "first tap shows the focus", lambda s: True)
    if s["focus"] != {"row": "buttons", "index": 0}:
        s = await d.act({"type": "nav", "dir": "up"}, "focus to the answers", lambda s: True)
    s = await d.act({"type": "nav", "dir": "right"}, "focus a category", lambda s: s["focus"]["index"] == 1)
    need(s["tree"]["slots"][1] == "open", f"left is not a category on the board: {s['tree']}")
    await asyncio.sleep(0.6)
    s = await d.act({"type": "nav", "dir": "ok"}, "tap opens it", lambda s: s["tree"]["level"] == 2)
    s = await d.act({"type": "nav", "dir": "back"}, "double tap goes back", lambda s: s["tree"]["level"] == 1)
    need(len(spoken(s)) == sentences + 1, "opening or going back said something")

    # 3. A how-many question: a counter. Right raises, OK says it.
    s = await d.act(
        {"type": "heard", "text": SUGAR}, "counter", lambda s: s["buttons"] is not None and "tree" in s
    )
    if s["tree"]["counter"]:
        need(s["buttons"]["options"][:3] == ["1", "-1", "+1"], f"counter wrong: {s['buttons']}")
        s = await d.act({"type": "pad", "dir": "right"}, "raise", lambda s: s["buttons"]["options"][0] == "2")
        await asyncio.sleep(0.2)
        s = await d.act({"type": "pad", "dir": "right"}, "raise", lambda s: s["buttons"]["options"][0] == "3")
        need(len(spoken(s)) == sentences + 1, "stepping the counter said something")
        await d.quiet()
        s = await d.act({"type": "pad", "dir": "ok"}, "say it", lambda s: len(spoken(s)) > sentences + 1)
        need(spoken(s)[-1] == "Three, please.", f"counter said {spoken(s)[-1]!r}")
    else:
        print(f"note: the how-many question got {s['buttons']} (not a failure)", flush=True)  # noqa: T201
        await d.quiet()
        s = await d.act({"type": "pad", "dir": "ok"}, "centre", lambda s: len(spoken(s)) > sentences + 1)
    await d.quiet()
    print(f"stats: {s['stats']}", flush=True)  # noqa: T201


async def conversation(d: Drive, slow: float) -> None:
    # 1. The other person offers a choice; the answer buttons appear and take the focus.
    s = await d.act(
        {"type": "heard", "text": "Do you want something to drink? Tea or coffee?"},
        "choice buttons",
        lambda s: s["buttons"] is not None,
    )
    d.take("buttons_ms")
    b = s["buttons"]
    need((b["kind"], b["options"]) == ("choice", ["tea", "coffee"]), f"buttons wrong: {b}")
    need(b.get("pad") == ["ok", "right"], f"two answers not on the pad's centre and right: {b.get('pad')}")
    need(s["focus"] == {"row": "buttons", "index": 0}, f"focus not on the first button: {s['focus']}")
    need(
        glasses_show(s, "< Do you want") and glasses_show(s, "Coffee"),
        "glasses do not mirror heard + buttons",
    )

    # 2. Navigate like the remote: right, then ok says "Coffee."
    s = await d.act({"type": "nav", "dir": "right"}, "focus moves right", lambda s: s["focus"]["index"] == 1)
    need(glasses_show(s, "[Coffee]"), "glasses do not bracket the focused button")
    await d.quiet()
    s = await d.act({"type": "nav", "dir": "ok"}, "button spoken", lambda s: s["history"][-1]["who"] == "me")
    need(s["history"][-1]["text"] == "Coffee", f"spoken {s['history'][-1]['text']!r}, wanted 'Coffee'")
    need(s["buttons"] is None and s["focus"] is None, "screen not cleared after speaking")

    # 2b. A how-many question: five answers on the five-way pad; one press of a pad key (as the Flipper's left
    # key sends it) says the answer in that position at once. A bounce of the same key must not answer twice.
    await five_way(d)

    # 3. An open question; the user types one letter per word.
    s = await d.act(
        {"type": "heard", "text": "What would you like with it?"},
        "open buttons",
        lambda s: s["buttons"] is not None,
    )
    d.take("buttons_ms")
    if s["buttons"]["kind"] != "open":  # the rules say open; a model may offer options here
        print(f"note: an open question got {s['buttons']} (not a failure)", flush=True)  # noqa: T201
    letters = "amolp"  # a mug of lemonade please / ... whatever the model makes of it
    started = time.monotonic()
    for ch in letters:
        await d.send({"type": "key", "letter": ch})
    d.state = {}
    s = await d.until(
        "suggestions for the typed letters", lambda s: s["typed"] == list(letters) and ready(s), slow
    )
    secs = time.monotonic() - started
    d.timings.append(("last of 5 key presses -> 3 suggestions", secs))
    d.take("suggest_ms")
    show({"type": "key", "letter": " ".join(letters)}, s, secs, None)
    need(len(s["suggestions"]) >= 1, "no suggestion")
    for g in s["suggestions"]:
        words = g["text"].lower().rstrip(".?").replace(",", "").split()
        need(
            len(words) == len(letters) and all(w[0] == c for w, c in zip(words, letters, strict=True)),
            f"suggestion does not fit the letters: {g['text']!r}",
        )
    need(s["focus"] == {"row": "suggestions", "index": 0}, f"focus not on the first suggestion: {s['focus']}")
    need(
        glasses_show(s, "> " + s["suggestions"][0]["text"][:20]), "glasses do not show the focused suggestion"
    )

    # 4. Tap a wrong word, pick another word with the same first letter, and let the sentence re-form.
    started = time.monotonic()
    s = await d.act(
        {"type": "correct", "suggestion": 0, "word": 2},
        "alternatives",
        lambda s: s["alternatives"] is not None and not s["alternatives"]["pending"],
        slow,
    )
    d.timings.append(("correct -> alternatives", time.monotonic() - started))
    d.take("alternatives_ms")
    opts = s["alternatives"]["options"]
    need(len(opts) >= 1 and all(o[0] == letters[2] for o in opts), f"alternatives wrong: {opts}")
    need(s["focus"]["row"] == "alternatives", "focus not on the alternatives")
    need(glasses_show(s, "["), "glasses do not bracket the word being corrected")
    chosen = opts[0]
    started = time.monotonic()
    s = await d.act(
        {"type": "alt", "index": 0},
        "re-formed suggestions",
        lambda s: ready(s) and s["typed"][2] == chosen,
        slow,
    )
    d.timings.append(("alt -> re-formed suggestions", time.monotonic() - started))
    d.take("suggest_ms")
    need(
        all(chosen in g["text"].lower() for g in s["suggestions"]),
        "the chosen word is not in every suggestion",
    )

    # 5. Say the first suggestion.
    said = s["suggestions"][0]["text"]
    await d.quiet()
    s = await d.act(
        {"type": "choose", "index": 0}, "sentence spoken", lambda s: s["history"][-1]["who"] == "me"
    )
    need(
        s["history"][-1]["text"] == said and s["typed"] == [],
        f"spoken {s['history'][-1]['text']!r}, wanted {said!r}",
    )

    # 6. Hold the turn.
    await d.quiet()
    s = await d.act(
        {"type": "quick", "id": "hold"},
        "quick reply spoken",
        lambda s: s["history"][-1]["text"] == "One moment, please.",
    )

    # 7. The same letters again: the sentence said before is offered again (design rule 5). With a heard line
    #    it leads only when the model also wrote it for that line; otherwise it is second.
    for ch in letters[:2] + chosen[0] + letters[3:]:
        await d.send({"type": "key", "letter": ch})
    d.state = {}
    s = await d.until("own phrase first", lambda s: ready(s) and len(s["typed"]) == len(letters), slow)
    show({"type": "key", "letter": "(same letters)"}, s, 0.0, None)
    d.take("suggest_ms")
    own = [i for i, g in enumerate(s["suggestions"]) if g["source"] == "phrase" and g["text"] == said]
    need(own and own[0] <= 1, f"the sentence said before is not first or second: {brief(s)['suggestions']}")

    # 8. Pure navigation: right to the second suggestion, then back twice, then clear.
    if len(s["suggestions"]) > 1:
        s = await d.act(
            {"type": "nav", "dir": "right"},
            "focus second suggestion",
            lambda s: s["focus"] == {"row": "suggestions", "index": 1},
        )
        need(glasses_show(s, "> " + s["suggestions"][1]["text"][:20]), "glasses focus mark did not move")
    s = await d.act({"type": "nav", "dir": "down"}, "focus quick row", lambda s: s["focus"]["row"] == "quick")
    s = await d.act(
        {"type": "nav", "dir": "back"}, "back removes a token", lambda s: len(s["typed"]) == len(letters) - 1
    )
    s = await d.act({"type": "clear"}, "cleared", lambda s: s["typed"] == [] and s["suggestions"] == [])
    st = s["stats"]
    print(f"stats: {st}", flush=True)  # noqa: T201
    need(st["sentences"] == d.start_sentences + 4, f"expected 4 more sentences spoken, got {st['sentences']}")


async def run(args: argparse.Namespace) -> int:
    base = f"http://127.0.0.1:{args.port}"
    async with aiohttp.ClientSession() as http:
        for path, kind in (
            ("/api/health", "json"),
            ("/", "text/html"),
            ("/stage", "text/html"),
            ("/qr.svg", "image/svg+xml"),
            ("/static/shared.js", "javascript"),
        ):
            async with http.get(base + path) as r:
                body = await r.read()
                print(
                    f"GET {path} -> {r.status} {r.headers.get('Content-Type')} {len(body)} bytes", flush=True
                )  # noqa: T201
                if r.status != 200 or kind not in (r.headers.get("Content-Type") or ""):
                    print(f"FAILED: {path}", flush=True)  # noqa: T201
                    return 1
        async with http.ws_connect(base + "/ws", headers={"Origin": base}) as ws:
            d = Drive(ws, args.timeout)
            d.pace = bool(args.timing)
            await d.until("first state", lambda s: True)
            d.start_sentences = d.state["stats"]["sentences"]  # the hub may have spoken before
            print(f"hello: {json.dumps(d.hello)}", flush=True)  # noqa: T201
            print(f"services: {d.state['services']}  glasses: {d.state['glasses']['driver']}", flush=True)  # noqa: T201
            about = {"services": d.state.get("services"), "glasses": d.state["glasses"].get("driver")}
            if args.watch:
                return await watch(d, args.watch, args.json, about)
            runs = max(1, args.timing or 1)
            for n in range(runs):
                if runs > 1:
                    print(f"--- run {n + 1} of {runs}", flush=True)  # noqa: T201
                    if d.state["typed"] or d.state["suggestions"]:  # a run that failed left letters behind
                        await d.act({"type": "clear"}, "cleared", lambda s: s["typed"] == [])
                    d.start_sentences = d.state["stats"]["sentences"]
                try:
                    if "tree" in d.state:  # [tree] enabled: the answer tree's conversation instead
                        await tree_conversation(d)
                    else:
                        await conversation(d, args.slow)
                except Failed as exc:
                    print(f"FAILED: {exc}", flush=True)  # noqa: T201
                    return 1
                # The voice reports speak_ms when playback starts, which can follow the last check.
                with contextlib.suppress(Failed):
                    await d.until("last timing", lambda s: False, 0.5)
            for what, secs in d.timings:
                print(f"time, {what}: {secs * 1000:.0f} ms", flush=True)  # noqa: T201
            if args.timing:
                print(timing_table(d.reported, runs), flush=True)  # noqa: T201
            if args.json:
                Path(args.json).write_text(json.dumps(timing_record(d, runs, about), indent=2) + "\n")
                print(f"wrote {args.json}", flush=True)  # noqa: T201
    print("ALL CHECKS PASSED", flush=True)  # noqa: T201
    return 0


async def watch(d: Drive, seconds: float, json_path: str | None, about: dict) -> int:
    """--watch: send nothing, only collect the hub's new timing values (e.g. heard_ms from the listener)."""
    d.watching = True
    with contextlib.suppress(Failed):
        await d.until("watching", lambda s: False, seconds)
    print(timing_table(d.reported, 0), flush=True)  # noqa: T201
    if json_path:
        record = {"watched_seconds": seconds, **timing_record(d, 0, about)}
        Path(json_path).write_text(json.dumps(record, indent=2) + "\n")
        print(f"wrote {json_path}", flush=True)  # noqa: T201
    return 0


def timing_summary(reported: dict[str, list[int]]) -> dict[str, dict]:
    """{key: {count, median_ms, slowest_ms, values_ms}} for every timing key (count 0 when not reported)."""
    out: dict[str, dict] = {}
    for key in TIMING_KEYS:
        values = reported.get(key) or []
        out[key] = {
            "count": len(values),
            "median_ms": statistics.median(values) if values else None,
            "slowest_ms": max(values) if values else None,
            "values_ms": list(values),
        }
    return out


def timing_record(d: Drive, runs: int, about: dict) -> dict:
    """What --json writes: the hub's timing values and demo_drive's own step times of all runs."""
    return {
        "runs": runs,
        **about,
        "timing": timing_summary(d.reported),
        "steps_ms": [{"step": what, "ms": round(secs * 1000)} for what, secs in d.timings],
    }


def timing_table(reported: dict[str, list[int]], runs: int) -> str:
    """Median and slowest of each timing key, as the hub reported them."""
    out = [f"hub timing over {runs} run(s) (ms):", f"  {'key':<16}{'count':>6}{'median':>8}{'slowest':>9}"]
    for key in TIMING_KEYS:
        values = reported.get(key) or []
        if values:
            out.append(f"  {key:<16}{len(values):>6}{statistics.median(values):>8.0f}{max(values):>9}")
        else:
            out.append(f"  {key:<16}{0:>6}{'not reported':>17}")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--timeout", type=float, default=5.0, help="seconds to wait for a quick step")
    p.add_argument("--slow", type=float, default=15.0, help="seconds to wait for model work")
    p.add_argument(
        "--timing",
        type=int,
        metavar="N",
        default=0,
        help="play the conversation N times and print the median and slowest of each state.timing key",
    )
    p.add_argument("--json", metavar="PATH", help="also write the timing values and step times as JSON")
    p.add_argument(
        "--watch",
        type=float,
        metavar="SECONDS",
        default=0.0,
        help="drive nothing: collect the hub's new timing values for SECONDS (heard_ms from the listener)",
    )
    return asyncio.run(run(p.parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main())
