"""The hub: one aiohttp process that serves the pages, holds the one State and runs the services.

Every page action goes through `state.reduce`; the effects it returns are run here as asyncio tasks. Work
that a newer action makes pointless (suggestions for letters that have since changed, answer buttons for an
older question) is cancelled, and the `set_*` helpers drop any result that arrives late anyway.
"""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import ipaddress
import json
import logging
import time
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlsplit

from aiohttp import WSMsgType, web

from . import APP_NAME, net, state, text, tree
from .config import Config
from .phrases import PhraseStore
from .state import QUICK, Buttons, State, Suggestion

log = logging.getLogger(__name__)

WEB_DIR = Path(__file__).resolve().parent / "web"
MAX_FRAME = 2048  # bytes in one page-to-hub frame
MAX_PAGES = 16  # open WebSockets at once
GLASSES_INTERVAL = 1 / 3  # text-only drivers: at most three refreshes a second
STATUS_INTERVAL = 1.0  # seconds between checks of the glasses' connection for the stage label
GLASSES_ACK_WAIT = 2.0  # seconds to wait for the arms' acknowledgement before reading last_ms
SEND_TIMEOUT = 2.0
SUGGEST_WAIT = 0.08  # after a key, wait this long for the next one before asking the model
PREPARE_DELAY = 0.05  # let the new options reach the pages before the voice starts preparing them
TYPING = {"key", "word", "backspace", "nav"}  # actions whose suggestions wait for a pause in typing
TIMING_KEYS = ("suggest_ms", "alternatives_ms", "buttons_ms", "speak_ms", "glasses_ms", "heard_ms")
MAX_QUEUED_SPEECH = 3  # sentences playing or waiting to play; more are dropped
STATIC_TYPES = {".html", ".js", ".css", ".svg", ".png", ".ico", ".json", ".woff2", ".webmanifest"}

CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
    "connect-src 'self' ws: wss:; font-src 'self'; object-src 'none'; base-uri 'none'; "
    "form-action 'none'; frame-ancestors 'none'"
)


# ---------------------------------------------------------------- what the hub needs from each service


class Engine(Protocol):
    async def suggest(self, heard: str | None, tokens: Sequence[str], k: int = 3) -> list[Suggestion]: ...
    async def alternatives(
        self, heard: str | None, tokens: Sequence[str], words: Sequence[str], index: int, k: int = 6
    ) -> list[str]: ...
    async def buttons(self, heard: str) -> Buttons | None: ...


class Listener(Protocol):
    async def start(self) -> None: ...
    async def stop(self) -> None: ...
    def mute(self, seconds: float) -> None: ...


class Speaker(Protocol):
    async def say(self, text: str) -> float: ...


class Glasses(Protocol):
    """A driver may also have `async show_scene(scene: list[dict])` (the 640 x 200 draw list); the hub
    calls it when present. The Glassly driver draws only scenes."""

    connected: bool

    async def start(self) -> None: ...
    async def show(self, lines: list[str]) -> None: ...
    async def stop(self) -> None: ...
    def on_tap(self, handler: Callable[[str], None]) -> None: ...


Render = Callable[[State, int, int], list[str]]
SceneRender = Callable[[State], list[dict]]


# ---------------------------------------------------------------- stand-ins when a service is missing


class PhraseOnlyEngine:
    """Used when engine.py is missing: the user's own sentences only, no model, no answer buttons."""

    def __init__(self, phrases: PhraseStore | None) -> None:
        self.phrases = phrases

    async def suggest(self, heard: str | None, tokens: Sequence[str], k: int = 3) -> list[Suggestion]:
        if self.phrases is None:
            return []
        return [Suggestion(w, text.display(w), "phrase") for w in self.phrases.match(tokens, k)]

    async def alternatives(
        self, heard: str | None, tokens: Sequence[str], words: Sequence[str], index: int, k: int = 6
    ) -> list[str]:
        return []

    async def buttons(self, heard: str) -> Buttons | None:
        return None


class NullListener:
    async def start(self) -> None:
        return None

    async def stop(self) -> None:
        return None

    def mute(self, seconds: float) -> None:
        return None


class SilentSpeaker:
    """Speaks nothing; remembers what it was asked to say."""

    name = "none"

    def __init__(self) -> None:
        self.said: list[str] = []

    async def say(self, text: str, on_start: Callable[[float], None] | None = None) -> float:
        self.said.append(text)
        if on_start is not None:
            on_start(0.0)
        return 0.0


class NoGlasses:
    connected = False

    async def start(self) -> None:
        return None

    async def show(self, lines: list[str]) -> None:
        return None

    async def stop(self) -> None:
        return None

    def on_tap(self, handler: Callable[[str], None]) -> None:
        return None


def plain_render(st: State, width: int = 38, lines: int = 5) -> list[str]:
    """Fallback used only if glasses/layout.py cannot be imported."""

    def cut(s: str) -> str:
        return s if len(s) <= width else s[: width - 3] + "..."

    out: list[str] = []
    if st.heard is not None:
        out.append(cut("< " + st.heard.text))
    if st.buttons is not None and st.buttons.kind != "open":
        out.append(cut("  ".join(st.buttons.options)))
    for g in st.suggestions[:3]:
        out.append(cut("  " + g.text))
    if st.speaking:
        out = out[: lines - 1] + [cut(">> " + st.speaking)]
    return out[:lines]


def default_render() -> Render:
    try:
        from .glasses.layout import render
    except Exception as exc:  # noqa: BLE001 - any failure means: use the fallback
        log.warning("glasses layout not available (%s); using a plain layout", exc)
        return plain_render
    return render


def no_scene(st: State) -> list[dict]:
    return []


def default_scene() -> SceneRender:
    try:
        from .glasses.scene import render_scene
    except Exception as exc:  # noqa: BLE001 - any failure means: no scene, the text lines still work
        log.warning("glasses scene not available (%s); drawing text lines only", exc)
        return no_scene
    return render_scene


def fallback_glasses() -> Glasses:
    try:
        from .glasses.sim import SimGlasses
    except Exception:  # noqa: BLE001
        return NoGlasses()
    return SimGlasses()


async def _maybe_await(value: Any) -> Any:
    if inspect.isawaitable(value):
        return await value
    return value


def _takes_on_start(fn: Callable[..., Any]) -> bool:
    """True when a speaker's say() accepts on_start (tts.Speaker does; the stand-ins may not)."""
    try:
        return "on_start" in inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False


# ---------------------------------------------------------------- the hub


class Hub:
    def __init__(
        self,
        cfg: Config,
        *,
        engine: Engine,
        listener: Listener,
        speaker: Speaker,
        glasses: Glasses,
        remote: Any = None,
        store: PhraseStore | None = None,
        token: str,
        services: dict | None = None,
        render: Render | None = None,
        scene: SceneRender | None = None,
        phone_url: str | None = None,
        listen_on_start: bool = False,
        clock: Callable[[], float] = time.time,
        fuller: Any = None,
    ) -> None:
        self.cfg = cfg
        self.fuller = fuller  # fuller.Writer for the answer tree's "Yes >" / "No >", or None (off)
        self.engine = engine
        self.listener = listener
        self.speaker = speaker
        self.glasses = glasses
        self.remote = remote
        self.store = store
        self.token = token
        self.render = render or default_render()
        self.scene_render = scene or default_scene()
        self.suggest_wait = SUGGEST_WAIT
        self.phone_url = phone_url or net.phone_url("127.0.0.1", cfg.hub.port, None)
        self.listen_on_start = listen_on_start
        self.clock = clock

        self.state = state.new_state()
        # The page labels the driver actually running: make_glasses falls back to the simulator.
        sim = type(glasses).__name__ == "SimGlasses"
        self.state.glasses["driver"] = "sim" if sim else cfg.glasses.driver
        if services:
            self.state.services.update(services)
        tree_cfg = getattr(cfg, "tree", None)
        if tree_cfg is not None and tree_cfg.enabled:
            # Read once here; a broken phrase file stops the start with its message (config.load does too).
            self.state.tree = tree.new_tree(tree.load_phrases(tree_cfg.phrases))
            self.state.buttons = tree.view(self.state.tree)

        self.pages: set[web.WebSocketResponse] = set()
        self.tasks: dict[str, asyncio.Task] = {}  # superseded work, one slot per kind
        self.background: set[asyncio.Task] = set()  # playback, listener switching, device starts
        self._speak_lock = asyncio.Lock()
        self._speaking_count = 0
        self._dirty = asyncio.Event()
        self._glasses_dirty = asyncio.Event()
        self._shown: list[str] | None = None
        self._shown_scene: list[dict] | None = None
        self._loops: list[asyncio.Task] = []
        self._loop: asyncio.AbstractEventLoop | None = None
        self._qr: bytes | None = None
        self.closing = False
        # Audio prepared ahead of the choice: one synthesis at a time, in one task.
        self._prep_task: asyncio.Task | None = None
        self._prep_now: str | None = None  # the text being synthesised right now
        self._prep_halting: asyncio.Task | None = None  # finishing the text about to be spoken, then stops
        self._standing = [spoken for _, _, spoken in QUICK]  # always worth having ready
        self._scene_tasks: set[asyncio.Task] = set()
        # Timing: when the action that started each kind of work arrived (time.monotonic()).
        self._acted = time.monotonic()
        self._action_kind = ""
        self._heard_ended: float | None = None
        if not isinstance(getattr(self.state, "timing", None), dict):
            self.state.timing = dict.fromkeys(TIMING_KEYS)  # type: ignore[attr-defined]

    # ------------------------------------------------------------ actions

    async def handle(self, action: object) -> None:
        """Run one action from a page; raises ValueError when it is malformed."""
        if not isinstance(action, dict):
            raise ValueError("an action must be an object")
        self._acted = time.monotonic()
        self._action_kind = str(action.get("type", ""))
        version = self.state.version
        t = self.state.tree
        level = (t.open, t.count) if t is not None else None
        effects = state.reduce(self.state, action, self.clock())
        if self.state.version != version or self._action_kind == "clear":
            self._cancel_prepare()  # the options being prepared are gone; never let it pile up
        self._prune()
        for effect in effects:
            self._run(effect)
        if t is not None and not effects and level != (t.open, t.count):
            self._fill_fuller_from_cache()  # answers that came while a category was open
            self._prepare_shown()  # the answer tree opened a category or stepped its counter
        self.changed()

    def nav(self, direction: str) -> None:
        """For the glasses and the remote; safe to call from another thread."""
        if direction not in state.DIRS or self._loop is None or self.closing:
            return
        self._loop.call_soon_threadsafe(self._spawn, self._safe_handle({"type": "nav", "dir": direction}))

    def pad(self, direction: str) -> None:
        """For a five-button remote (remote.py): its five keys pick a five-way answer directly (`pad`),
        back stays `nav`. Safe to call from another thread."""
        if direction not in state.PAD:
            self.nav(direction)
            return
        if self._loop is None or self.closing:
            return
        self._loop.call_soon_threadsafe(self._spawn, self._safe_handle({"type": "pad", "dir": direction}))

    async def heard(self, said: str, ended_at: float | None = None) -> None:
        """For the microphone: what the other person just said. `ended_at` is time.monotonic() at the end
        of the utterance's audio; it times the way from the end of speech to the answer buttons."""
        said = " ".join(said.split())[: state.MAX_TEXT]
        if not said:
            return
        ok = isinstance(ended_at, int | float) and not isinstance(ended_at, bool)
        self._heard_ended = float(ended_at) if ok else None
        try:
            await self._safe_handle({"type": "heard", "text": said})
        finally:
            self._heard_ended = None

    async def _safe_handle(self, action: dict) -> None:
        try:
            await self.handle(action)
        except ValueError as exc:
            log.info("ignored %s from a device: %s", action.get("type"), exc)

    # ------------------------------------------------------------ effects

    def _run(self, effect: tuple) -> None:
        kind = effect[0]
        if kind == "suggest":
            # While keys come in, wait for a pause: the next key cancels this task before the model is asked.
            wait = self.suggest_wait if self._action_kind in TYPING else 0.0
            self._replace("suggest", self._suggest(wait, self._acted))
        elif kind == "buttons":
            self._replace("buttons", self._buttons(effect[1], self._acted, self._heard_ended))
        elif kind == "alternatives":
            self._replace("alternatives", self._alternatives(effect[1], effect[2], self._acted))
        elif kind == "speak":
            self._speak(effect[1], effect[2], keep=len(effect) > 3 and bool(effect[3]))
        elif kind == "listen":
            self._spawn(self._listen(bool(effect[1])))
        else:
            log.error("unknown effect %r", kind)

    def _replace(self, slot: str, coro: Awaitable[None]) -> None:
        old = self.tasks.get(slot)
        if old is not None and not old.done():
            old.cancel()
        task = asyncio.ensure_future(coro)
        self.tasks[slot] = task
        task.add_done_callback(self._log_failure)

    def _spawn(self, coro: Awaitable[None]) -> None:
        task = asyncio.ensure_future(coro)
        self.background.add(task)
        task.add_done_callback(self.background.discard)
        task.add_done_callback(self._log_failure)

    @staticmethod
    def _log_failure(task: asyncio.Task) -> None:
        if not task.cancelled() and task.exception() is not None:
            log.error("background work failed", exc_info=task.exception())

    def _cancel(self, slot: str) -> None:
        task = self.tasks.pop(slot, None)
        if task is not None and not task.done():
            task.cancel()

    def _prune(self) -> None:
        """Cancel work whose result could no longer be used."""
        if not self.state.typed:
            self._cancel("suggest")
        if self.state.alternatives is None:
            self._cancel("alternatives")
        if self.state.heard is None:
            self._cancel("buttons")  # what they were for was dropped

    def _heard_text(self) -> str | None:
        return self.state.heard.text if self.state.heard else None

    def _timeout(self, seconds: float) -> float:
        return max(1.0, seconds * 2 + 1.0)  # the engine has its own timeouts; this one only stops a hang

    def _timed(self, key: str, since: float | None) -> None:
        """Write the milliseconds since `since` (time.monotonic()) into state.timing[key]."""
        if since is None:
            return
        timing = getattr(self.state, "timing", None)
        if not isinstance(timing, dict):
            timing = dict.fromkeys(TIMING_KEYS)
            self.state.timing = timing  # type: ignore[attr-defined]
        timing[key] = max(0, round((time.monotonic() - since) * 1000))

    async def _suggest(self, wait: float = 0.0, since: float | None = None) -> None:
        version = self.state.version
        tokens = list(self.state.typed)
        if wait > 0:
            # A following key cancels this task here, before any request reaches the model server.
            await asyncio.sleep(wait)
            if version != self.state.version:
                return
        shown_early = False

        def early(first: list) -> None:
            # Fewer than three came back: show those at once; the engine then fills the empty rows.
            nonlocal shown_early
            if first and state.set_suggestions(self.state, version, list(first)[:3]):
                shown_early = True
                self._timed("suggest_ms", since)
                self.changed()
                self._prepare_shown()

        try:
            async with asyncio.timeout(self._timeout(self.cfg.sentence.timeout)):
                found = await self._engine_suggest(tokens, early)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("suggestions failed for %s", tokens)
            found = []
        if shown_early:
            # The user may already be moving the focus or correcting a word on the early list: add below it.
            if state.add_suggestions(self.state, version, list(found)):
                self.changed()
                self._prepare_shown()
        elif state.set_suggestions(self.state, version, list(found)[:3]):
            self._timed("suggest_ms", since)
            self.changed()
            self._prepare_shown()

    async def _engine_suggest(self, tokens: list[str], early: Callable[[list], None]) -> list:
        try:
            takes_early = "early" in inspect.signature(self.engine.suggest).parameters
        except (TypeError, ValueError):
            takes_early = False
        if takes_early:
            return await self.engine.suggest(self._heard_text(), tokens, 3, early=early)
        return await self.engine.suggest(self._heard_text(), tokens, 3)  # an engine without `early`

    async def _buttons(self, said: str, since: float | None = None, ended: float | None = None) -> None:
        version = self.state.version
        try:
            async with asyncio.timeout(self._timeout(self.cfg.buttons.timeout)):
                found = await self.engine.buttons(said)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("answer buttons failed")
            found = None
        if state.set_buttons(self.state, version, found):
            self._timed("buttons_ms", since)
            self._timed("heard_ms", ended)
            self.changed()
            self._prepare_shown()
            self._ask_fuller()

    def _ask_fuller(self) -> None:
        """Answer tree, `[tree] fuller`: fuller yes and no answers for this question, in the background, after
        level one is already on screen. A cached question is filled at once."""
        heard = tree.wants_fuller(self.state) if self.fuller is not None else None
        if heard is None:
            return
        cached = self.fuller.cached(heard)
        if cached is not None:
            if cached and tree.set_fuller(self.state, heard, cached):
                self.changed()
            return
        self._replace("fuller", self._fuller(heard))

    def _fill_fuller_from_cache(self) -> None:
        heard = tree.wants_fuller(self.state) if self.fuller is not None else None
        cached = self.fuller.cached(heard) if heard is not None else None
        if cached:
            tree.set_fuller(self.state, heard, cached)  # refused while a category is open

    async def _fuller(self, heard: str) -> None:
        found = await self.fuller.write(heard)
        if found and tree.set_fuller(self.state, heard, found):
            self.changed()

    async def _alternatives(self, s: int, w: int, since: float | None = None) -> None:
        version = self.state.version
        words = list(self.state.suggestions[s].words)
        tokens = list(self.state.typed)
        try:
            async with asyncio.timeout(self._timeout(self.cfg.sentence.timeout)):
                options = await self.engine.alternatives(self._heard_text(), tokens, words, w, 6)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("alternatives failed")
            options = []
        if state.set_alternatives(self.state, version, list(options)):
            self._timed("alternatives_ms", since)
            self.changed()

    # ------------------------------------------------------------ audio ahead of the choice

    def _shown_texts(self) -> list[str]:
        """What a single tap could speak now, in the order it is likely to be chosen."""
        buttons: list[str] = []
        b = self.state.buttons
        if self.state.tree is not None and b is not None and tree.slots(self.state.tree):
            buttons = tree.spoken_texts(self.state.tree)  # a category label is never spoken
        elif b is not None and b.kind != "open":
            buttons = [o[:1].upper() + o[1:] for o in b.options]  # as state.reduce speaks a button
        sentences = [g.text for g in self.state.suggestions]
        return sentences + buttons if self.state.typed else buttons + sentences

    def _prepare_shown(self) -> None:
        self._prepare_soon(self._shown_texts())

    def _prepare_soon(self, texts: Sequence[str]) -> None:
        """Synthesise `texts` (then the quick replies) into the voice's cache, one at a time, in the
        background. A newer call replaces an older one."""
        prepare = getattr(self.speaker, "prepare", None)
        if prepare is None or self.closing:
            return
        wanted = list(dict.fromkeys([*texts, *self._standing]))
        self._cancel_prepare()
        halting = self._prep_halting
        if halting is not None and halting.done():
            halting = None
        self._prep_task = asyncio.ensure_future(self._prepare_run(prepare, wanted, halting))
        self._prep_task.add_done_callback(self._log_failure)

    async def _prepare_run(
        self, prepare: Callable[..., Any], texts: list[str], after: asyncio.Task | None = None
    ) -> None:
        await asyncio.sleep(PREPARE_DELAY)
        if after is not None:
            # One synthesis at a time: the chosen sentence being finished goes first.
            with contextlib.suppress(Exception):
                await asyncio.shield(after)
        me = asyncio.current_task()
        try:
            for said in texts:
                if self._prep_task is not me:  # halted by a choice, or replaced
                    break
                self._prep_now = said
                try:
                    await _maybe_await(prepare([said]))
                except asyncio.CancelledError:
                    raise
                except Exception:
                    log.exception("could not prepare the voice for a sentence of %d characters", len(said))
        finally:
            if self._prep_task is me or self._prep_halting is me:
                self._prep_now = None

    def _cancel_prepare(self, keep: str | None = None) -> None:
        """Stop preparing audio. When `keep` is the text being synthesised right now, let that one finish
        (the voice waits for it and reuses it) and stop after it."""
        task = self._prep_task
        if task is None or task.done():
            # A task halted for the chosen sentence is left to finish it: cancelling it would throw the
            # audio away and the voice would synthesise the sentence again from the start.
            return
        self._prep_task = None
        if keep is not None and self._prep_now == keep:
            self._prep_halting = task
            return
        task.cancel()

    def _speak(self, said: str, words: list[str] | None, keep: bool = False) -> None:
        # The user has chosen: the screen clears now, the voice follows (in order, if several are queued).
        if self._speaking_count >= MAX_QUEUED_SPEECH:
            # Nothing is recorded and the screen keeps the sentence, so the user can tap again later.
            log.warning("speech queue is full; dropped a sentence of %d characters", len(said))
            return
        if not keep:
            # A reply that holds the turn ("One moment") leaves the work being composed running.
            for slot in ("suggest", "alternatives", "buttons"):
                self._cancel(slot)
        chosen_at = self._acted
        if not keep:
            # One synthesis at a time: the chosen sentence goes first. A reply that holds the turn leaves
            # the options on show, so their preparation goes on (quick replies are prepared at start-up).
            self._cancel_prepare(keep=said)
        state.spoken(self.state, said, words, self.clock(), keep=keep)
        if self.store is not None:
            try:
                self.store.record(words or text.normalise(said), self.clock())
            except Exception:
                log.exception("could not record the phrase")
        self._speaking_count += 1
        self._spawn(self._play(said, chosen_at))

    async def _play(self, said: str, chosen_at: float | None = None) -> None:
        try:
            async with self._speak_lock:
                self.state.speaking = said
                self.changed()
                # Mute before playing; the length is only known once the voice has made the audio.
                self.listener.mute(max(1.0, len(said) * 0.09) + 0.5)
                started = time.monotonic()

                def on_start(seconds: float) -> None:
                    # The real length is known now: mute for exactly the audio, measured from playback start.
                    nonlocal started
                    started = time.monotonic()
                    self.listener.mute(seconds)
                    self._timed("speak_ms", chosen_at)
                    self.changed()

                try:
                    if _takes_on_start(self.speaker.say):
                        length = float(await self.speaker.say(said, on_start=on_start) or 0.0)
                    else:
                        length = float(await self.speaker.say(said) or 0.0)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    log.exception("the voice failed for %r", said)
                    length = 0.0
                left = length - (time.monotonic() - started)
                if left > 0:  # say() returned before the audio ended
                    self.listener.mute(left + 0.3)
                    await asyncio.sleep(left)
                else:
                    self.listener.mute(0.3)
        finally:
            self._speaking_count -= 1
            if self._speaking_count <= 0:
                self._speaking_count = 0
                state.done_speaking(self.state)
                self.changed()

    async def _listen(self, on: bool) -> None:
        try:
            await (self.listener.start() if on else self.listener.stop())
        except Exception:
            log.exception("could not %s the microphone", "start" if on else "stop")
            self.state.listening = False
            self.changed()

    # ------------------------------------------------------------ sending

    def changed(self) -> None:
        self._dirty.set()

    def _refresh_lines(self) -> None:
        try:
            lines = list(self.render(self.state, self.cfg.glasses.width, self.cfg.glasses.lines))
        except Exception:
            log.exception("glasses layout failed")
            lines = []
        try:
            scene = [dict(item) for item in self.scene_render(self.state)]
        except Exception:
            log.exception("glasses scene failed")
            scene = []
        self.state.glasses["lines"] = lines
        self.state.glasses["scene"] = scene
        self.state.glasses["connected"] = bool(getattr(self.glasses, "connected", False))
        if lines != self._shown or scene != self._shown_scene:
            self._glasses_dirty.set()

    def state_message(self) -> str:
        self._refresh_lines()
        return json.dumps({"type": "state", "state": state.to_json(self.state)})

    def hello_message(self) -> str:
        quick = [{"id": qid, "label": label} for qid, label, _ in QUICK]
        return json.dumps({"type": "hello", "app": APP_NAME, "quick": quick, "keyboard": "qwerty"})

    async def _send(self, ws: web.WebSocketResponse, message: str) -> None:
        try:
            async with asyncio.timeout(SEND_TIMEOUT):
                await ws.send_str(message)
        except Exception:  # a slow or gone page must not hold up the others
            log.info("dropping a page that stopped answering")
            self.pages.discard(ws)
            try:
                async with asyncio.timeout(SEND_TIMEOUT):
                    await ws.close()
            except asyncio.CancelledError:
                # aiohttp's write buffer shares one drain future, which the timeout above has cancelled;
                # close() awaits it again. Only a cancel of this task itself (hub.stop) may go on.
                task = asyncio.current_task()
                if task is not None and task.cancelling():
                    raise
            except Exception:  # noqa: BLE001, S110 - the page is gone either way
                pass

    async def _broadcast_loop(self) -> None:
        while True:
            await self._dirty.wait()
            self._dirty.clear()
            try:
                message = self.state_message()
                if self.pages:
                    sends = (self._send(ws, message) for ws in list(self.pages))
                    await asyncio.gather(*sends, return_exceptions=True)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("broadcast failed")

    async def _glasses_loop(self) -> None:
        while True:
            await self._glasses_dirty.wait()
            self._glasses_dirty.clear()
            lines = list(self.state.glasses.get("lines") or [])
            scene = list(self.state.glasses.get("scene") or [])
            show_scene = getattr(self.glasses, "show_scene", None)
            try:
                if scene != self._shown_scene:
                    self._shown_scene = scene  # also for a text-only driver, so the loop is not woken again
                    if show_scene is not None:
                        # Handed over at once and not awaited here: the driver sends only the newest scene,
                        # so a focus move never waits behind the acknowledgement of the screen before it.
                        self._push_scene(show_scene, scene)
                if lines != self._shown:
                    await self.glasses.show(lines)
                    self._shown = lines
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("could not update the glasses")
            if show_scene is None:
                await asyncio.sleep(GLASSES_INTERVAL)  # a text-only driver (stock G1) redraws slowly

    async def _status_loop(self) -> None:
        """The drivers do not report connects and drops, so look once a second and tell the pages."""
        while True:
            await asyncio.sleep(STATUS_INTERVAL)
            if bool(getattr(self.glasses, "connected", False)) != bool(self.state.glasses.get("connected")):
                self.changed()

    def _push_scene(self, show_scene: Callable[[list[dict]], Any], scene: list[dict]) -> None:
        task = asyncio.ensure_future(self._show_scene(show_scene, scene))
        self._scene_tasks.add(task)
        task.add_done_callback(self._scene_tasks.discard)
        task.add_done_callback(self._log_failure)

    async def _show_scene(self, show_scene: Callable[[list[dict]], Any], scene: list[dict]) -> None:
        before = getattr(self.glasses, "last_ms", None)
        try:
            await _maybe_await(show_scene(scene))
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("could not draw on the glasses")
            return
        # The driver sets last_ms when the arms acknowledge, after show_scene has returned: wait for it.
        waited = 0.0
        while getattr(self.glasses, "last_ms", None) == before and waited < GLASSES_ACK_WAIT:
            await asyncio.sleep(0.01)
            waited += 0.01
        last = getattr(self.glasses, "last_ms", None)  # seconds, from hand-over until both arms acknowledged
        if isinstance(last, int | float) and not isinstance(last, bool) and last >= 0:
            timing = getattr(self.state, "timing", None)
            ms = round(last * 1000)
            if isinstance(timing, dict) and timing.get("glasses_ms") != ms:
                timing["glasses_ms"] = ms
                self.changed()

    # ------------------------------------------------------------ life cycle

    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._loops = [
            asyncio.ensure_future(self._broadcast_loop()),
            asyncio.ensure_future(self._glasses_loop()),
            asyncio.ensure_future(self._status_loop()),
        ]
        self.glasses.on_tap(self.nav)
        self._spawn(self._start_glasses())
        if self.remote is not None:
            self._spawn(self._start_device("remote", self.remote))
        if self.listen_on_start:
            self.state.listening = True
            self._spawn(self._listen(True))
        self._prepare_soon([])  # the quick replies, so the first one plays at once
        self.changed()

    async def _start_device(self, what: str, device: Any) -> None:
        try:
            await _maybe_await(device.start())
        except Exception:
            log.exception("%s did not start; going on without it", what)
        self.changed()

    async def _start_glasses(self) -> None:
        """Start the glasses driver; if it fails, the simulator takes its place (taps still reach nav)."""
        try:
            await _maybe_await(self.glasses.start())
        except Exception as exc:  # noqa: BLE001
            driver = self.cfg.glasses.driver
            log.warning("glasses driver %r did not start (%s); using the simulator", driver, exc)
            failed = self.glasses
            with contextlib.suppress(Exception):
                async with asyncio.timeout(3.0):
                    await _maybe_await(failed.stop())
            self.glasses = fallback_glasses()
            self.state.glasses["driver"] = "sim"
            self._shown = self._shown_scene = None
            self.glasses.on_tap(self.nav)
            with contextlib.suppress(Exception):
                await _maybe_await(self.glasses.start())
        self.changed()

    async def close_pages(self) -> None:
        self.closing = True
        for ws in list(self.pages):
            with contextlib.suppress(Exception):
                await ws.close(code=1001, message=b"server shutting down")
        self.pages.clear()

    async def stop(self) -> None:
        self.closing = True
        work = [*self._loops, *self.tasks.values(), *self.background, *self._scene_tasks]
        work += [t for t in (self._prep_task, self._prep_halting) if t is not None]
        for task in work:
            task.cancel()
        await asyncio.gather(*work, return_exceptions=True)
        self.tasks.clear()
        for what, device in (
            ("microphone", self.listener),
            ("glasses", self.glasses),
            ("remote", self.remote),
        ):
            if device is None or not hasattr(device, "stop"):
                continue
            try:
                async with asyncio.timeout(3.0):
                    await _maybe_await(device.stop())
            except Exception:
                log.exception("%s did not stop cleanly", what)
        close = getattr(getattr(self.fuller, "llm", None), "close", None)
        if close is not None:
            with contextlib.suppress(Exception):
                await _maybe_await(close())

    def qr(self) -> bytes:
        if self._qr is None:
            self._qr = net.qr_svg(self.phone_url)
        return self._qr


# ---------------------------------------------------------------- the web app

HUB = web.AppKey("hub", Hub)
WEB = web.AppKey("web_dir", Path)


def _local(request: web.Request) -> bool:
    return net.is_loopback(request.remote)


def _host_ok(request: web.Request, hub: Hub) -> bool:
    """The Host header must name this machine by address (or localhost, or the printed phone URL's host).

    A DNS name is refused: a web site whose name is re-pointed at 127.0.0.1 (DNS rebinding) would otherwise
    count as loopback and same-origin and could drive the hub from the laptop's browser."""
    try:
        host = urlsplit("//" + request.host).hostname or ""
    except ValueError:
        return False
    host = host.split("%", 1)[0]
    if host == "localhost" or host == (urlsplit(hub.phone_url).hostname or "").lower():
        return bool(host)
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


@web.middleware
async def pairing(request: web.Request, handler: Callable) -> web.StreamResponse:
    """Loopback clients pass; anyone else needs the token once (?t=...), which sets a cookie."""
    hub = request.app[HUB]
    if not _host_ok(request, hub):
        return web.Response(status=403, text="Wrong host: open the hub by its address.\n")
    if _local(request) or net.token_ok(request.cookies.get(net.COOKIE), hub.token):
        return await handler(request)
    if net.token_ok(request.query.get(net.PAIR_PARAM), hub.token):
        if request.path == "/ws" or request.method != "GET":
            return await handler(request)
        # Drop the token from the address bar so it is not kept in history or shown on screen.
        response = web.Response(status=303, headers={"Location": request.rel_url.path or "/"})
        # Lax, not Strict: a phone opens this link from a QR scanner, which is a cross-site navigation, and a
        # Strict cookie is not sent on the redirect that follows, so the phone would be asked to pair again.
        response.set_cookie(
            net.COOKIE, hub.token, httponly=True, samesite="Lax", path="/", max_age=net.COOKIE_MAX_AGE
        )
        return response
    return web.Response(status=403, text="Pair this device first: scan the QR code on the stage page.\n")


_HEADERS = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Cache-Control": "no-store",
}


@web.middleware
async def headers(request: web.Request, handler: Callable) -> web.StreamResponse:
    try:
        response = await handler(request)
    except web.HTTPException as exc:
        for key, value in _HEADERS.items():
            exc.headers.setdefault(key, value)
        raise
    if not response.prepared:
        for key, value in _HEADERS.items():
            response.headers.setdefault(key, value)
    return response


def _page(name: str) -> Callable[[web.Request], Awaitable[web.StreamResponse]]:
    async def handler(request: web.Request) -> web.StreamResponse:
        path = request.app[WEB] / name
        if not path.is_file():
            return web.Response(status=503, text=f"{name} is not built yet.\n")
        return web.FileResponse(path, headers={"Content-Type": "text/html; charset=utf-8"})

    return handler


async def static(request: web.Request) -> web.StreamResponse:
    root = request.app[WEB].resolve()
    name = request.match_info["name"]
    try:
        path = (root / name).resolve()
    except (OSError, ValueError):
        raise web.HTTPNotFound() from None
    if not path.is_relative_to(root) or path.suffix not in STATIC_TYPES or not path.is_file():
        raise web.HTTPNotFound()
    return web.FileResponse(path)


async def health(request: web.Request) -> web.Response:
    return web.json_response({"ok": True})


async def qr(request: web.Request) -> web.Response:
    return web.Response(body=request.app[HUB].qr(), content_type="image/svg+xml")


def _same_origin(request: web.Request) -> bool:
    """Block other web sites open in the laptop's browser from driving the hub (loopback needs no token)."""
    origin = request.headers.get("Origin")
    if origin is None:
        return True  # not a browser, or a same-origin request from an old one
    try:
        parts = urlsplit(origin)
    except ValueError:
        return False
    return parts.scheme in ("http", "https") and parts.netloc == request.host


async def websocket(request: web.Request) -> web.StreamResponse:
    hub = request.app[HUB]
    if not _same_origin(request):
        return web.Response(status=403, text="Wrong origin.\n")
    if len(hub.pages) >= MAX_PAGES or hub.closing:
        return web.Response(status=503, text="Too many pages are open.\n")
    # Frames above MAX_FRAME get an error message; only absurd ones (over 64 KiB) close this connection.
    ws = web.WebSocketResponse(heartbeat=20.0, max_msg_size=64 * 1024)
    await ws.prepare(request)
    hub.pages.add(ws)
    try:
        await ws.send_str(hub.hello_message())
        await ws.send_str(hub.state_message())
        async for msg in ws:
            if msg.type == WSMsgType.TEXT:
                error = await _frame(hub, msg.data)
                if error:
                    await ws.send_str(json.dumps({"type": "error", "message": error}))
            elif msg.type == WSMsgType.BINARY:
                await ws.send_str(json.dumps({"type": "error", "message": "send text frames only"}))
            elif msg.type == WSMsgType.ERROR:
                log.info("page connection error: %s", ws.exception())
    except (ConnectionError, asyncio.CancelledError):
        pass
    finally:
        hub.pages.discard(ws)
    return ws


async def _frame(hub: Hub, data: str) -> str | None:
    """Handle one text frame; returns the error message for the page, or None."""
    if len(data.encode("utf-8")) > MAX_FRAME:
        return f"frame is larger than {MAX_FRAME} bytes"
    try:
        action = json.loads(data)
    except ValueError:
        return "frame is not JSON"
    if not isinstance(action, dict):
        return "an action must be an object"
    try:
        await hub.handle(action)
    except ValueError as exc:
        return str(exc)[:200]
    except Exception:
        log.exception("action %r failed", action.get("type"))
        return "the hub could not do that"
    return None


def create_app(
    cfg: Config,
    *,
    engine: Engine,
    listener: Listener,
    speaker: Speaker,
    glasses: Glasses,
    remote: Any = None,
    store: PhraseStore | None = None,
    token: str | None = None,
    services: dict | None = None,
    render: Render | None = None,
    scene: SceneRender | None = None,
    phone_url: str | None = None,
    listen_on_start: bool = False,
    web_dir: Path | None = None,
    fuller: Any = None,
) -> web.Application:
    """Build the aiohttp app. Every service is passed in, so tests and --fake-* runs inject stand-ins."""
    hub = Hub(
        cfg,
        engine=engine,
        listener=listener,
        speaker=speaker,
        glasses=glasses,
        remote=remote,
        store=store,
        token=token or net.new_token(),
        services=services,
        render=render,
        scene=scene,
        phone_url=phone_url,
        listen_on_start=listen_on_start,
        fuller=fuller,
    )
    app = web.Application(middlewares=[headers, pairing], client_max_size=64 * 1024)
    app[HUB] = hub
    app[WEB] = web_dir or WEB_DIR
    app.router.add_get("/", _page("phone.html"))
    app.router.add_get("/stage", _page("stage.html"))
    app.router.add_get("/static/{name:[A-Za-z0-9_.-]+}", static)
    # Pages that load their files by a relative name ("phone.js") from "/" get them too.
    app.router.add_get("/{name:[A-Za-z0-9_-]+\\.(?:js|css|svg|png|ico)}", static)
    app.router.add_get("/ws", websocket)
    app.router.add_get("/qr.svg", qr)
    app.router.add_get("/api/health", health)

    async def on_startup(app: web.Application) -> None:
        await app[HUB].start()

    async def on_shutdown(app: web.Application) -> None:
        await app[HUB].close_pages()

    async def on_cleanup(app: web.Application) -> None:
        await app[HUB].stop()

    app.on_startup.append(on_startup)
    app.on_shutdown.append(on_shutdown)
    app.on_cleanup.append(on_cleanup)
    return app
