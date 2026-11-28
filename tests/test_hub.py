"""The hub over a real aiohttp test server, with stand-ins for the engine, voice, microphone and glasses."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest
from aiohttp import WSMsgType, web
from aiohttp.test_utils import TestClient, TestServer

from oneletter import config, net, text
from oneletter import hub as hub_module
from oneletter.glasses.scene import render_scene
from oneletter.glasses.sim import SimGlasses
from oneletter.hub import HUB, MAX_FRAME, MAX_QUEUED_SPEECH, Hub, create_app, plain_render
from oneletter.phrases import PhraseStore
from oneletter.state import Buttons, Suggestion

TOKEN = net.new_token()  # made per run, so no secret-looking string sits in the repo
WORDS = {
    "i": ["i", "it", "in"],
    "w": ["would", "want", "will"],
    "l": ["like", "love", "leave"],
    "t": ["tea", "to", "the"],
    "c": ["coffee", "cup", "can"],
}


class FakeEngine:
    def __init__(self, delay: float = 0.0) -> None:
        self.delay = delay
        self.calls: list[tuple[str, Any]] = []

    async def suggest(self, heard: str | None, tokens: Sequence[str], k: int = 3) -> list[Suggestion]:
        self.calls.append(("suggest", list(tokens)))
        await asyncio.sleep(self.delay)
        out = []
        for n in range(k):
            words = [t if len(t) > 1 else WORDS.get(t, [t + "x"] * 3)[n] for t in tokens]
            out.append(Suggestion(words, text.display(words), "model"))
        return out

    async def alternatives(
        self, heard: str | None, tokens: Sequence[str], words: Sequence[str], index: int, k: int = 6
    ) -> list[str]:
        self.calls.append(("alternatives", (list(tokens), list(words), index)))
        await asyncio.sleep(self.delay)
        letter = words[index][0]
        return [w for w in WORDS.get(letter, []) if w != words[index]][:k]

    async def buttons(self, heard: str) -> Buttons | None:
        self.calls.append(("buttons", heard))
        await asyncio.sleep(self.delay)
        if " or " in heard:
            return Buttons("choice", ["tea", "coffee"])
        if heard.endswith("?"):
            return Buttons("yes_no", ["yes", "no"])
        return Buttons("open", [])


class FakeSpeaker:
    def __init__(self) -> None:
        self.said: list[str] = []

    async def say(self, said: str) -> float:
        self.said.append(said)
        return 0.0


class FakeListener:
    def __init__(self) -> None:
        self.events: list[Any] = []

    async def start(self) -> None:
        self.events.append("start")

    async def stop(self) -> None:
        self.events.append("stop")

    def mute(self, seconds: float) -> None:
        self.events.append(("mute", seconds))


class FakeGlasses:
    connected = True

    def __init__(self) -> None:
        self.shown: list[tuple[float, list[str]]] = []
        self.started = self.stopped = False
        self.handler: Callable[[str], None] | None = None

    async def start(self) -> None:
        self.started = True

    async def show(self, lines: list[str]) -> None:
        self.shown.append((asyncio.get_running_loop().time(), list(lines)))

    async def stop(self) -> None:
        self.stopped = True

    def on_tap(self, handler: Callable[[str], None]) -> None:
        self.handler = handler


class Kit:
    def __init__(self, client: TestClient, app: web.Application) -> None:
        self.client = client
        self.app = app
        self.hub: Hub = app[HUB]


@pytest.fixture
def web_dir(tmp_path: Path) -> Path:
    (tmp_path / "phone.html").write_text("<!doctype html><title>phone</title>")
    (tmp_path / "stage.html").write_text("<!doctype html><title>stage</title>")
    (tmp_path / "shared.js").write_text("export const x = 1;")
    return tmp_path


@pytest.fixture
async def make_kit(web_dir: Path):
    kits: list[Kit] = []

    async def make(
        remote_ip: str | None = None,
        delay: float = 0.0,
        glasses: Any = None,
        speaker: Any = None,
        render: Any = plain_render,
    ) -> Kit:
        app = create_app(
            config.load(None),
            engine=FakeEngine(delay),
            listener=FakeListener(),
            speaker=speaker or FakeSpeaker(),
            glasses=glasses or FakeGlasses(),
            store=PhraseStore(":memory:"),
            token=TOKEN,
            render=render,
            web_dir=web_dir,
        )
        if remote_ip is not None:

            @web.middleware
            async def pretend(request: web.Request, handler):
                return await handler(request.clone(remote=remote_ip))

            app.middlewares.insert(0, pretend)
        client = TestClient(TestServer(app))
        await client.start_server()
        kit = Kit(client, app)
        kits.append(kit)
        return kit

    yield make
    for kit in kits:
        await kit.client.close()


async def recv(ws, kind: str | None = None, timeout: float = 2.0) -> dict:
    while True:
        msg = await asyncio.wait_for(ws.receive(), timeout)
        assert msg.type == WSMsgType.TEXT, msg
        data = json.loads(msg.data)
        if kind is None or data["type"] == kind:
            return data


async def until(ws, pred: Callable[[dict], bool], timeout: float = 2.0) -> dict:
    """The first state message whose state satisfies pred."""
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while True:
        data = await recv(ws, "state", max(0.01, end - loop.time()))
        if pred(data["state"]):
            return data["state"]


async def connect(kit: Kit):
    ws = await kit.client.ws_connect("/ws")
    hello = await recv(ws)
    assert hello["type"] == "hello"
    first = await recv(ws)
    assert first["type"] == "state"
    return ws, hello, first["state"]


async def send(ws, action: dict) -> None:
    await ws.send_str(json.dumps(action))


async def type_letters(ws, letters: str) -> dict:
    for letter in letters:
        await send(ws, {"type": "key", "letter": letter})
    return await until(ws, lambda s: s["typed"] == list(letters) and not s["pending"] and s["suggestions"])


# ---------------------------------------------------------------- routes and pairing


async def test_health_pages_and_qr(make_kit) -> None:
    kit = await make_kit()
    r = await kit.client.get("/api/health")
    assert r.status == 200 and await r.json() == {"ok": True}
    assert "frame-ancestors 'none'" in r.headers["Content-Security-Policy"]
    r = await kit.client.get("/")
    assert r.status == 200 and "phone" in await r.text()
    r = await kit.client.get("/stage")
    assert r.status == 200 and "stage" in await r.text()
    r = await kit.client.get("/static/shared.js")
    assert r.status == 200 and "javascript" in r.headers["Content-Type"]
    r = await kit.client.get("/qr.svg")
    assert r.status == 200 and r.headers["Content-Type"].startswith("image/svg+xml")
    assert b"<svg" in await r.read()


async def test_static_does_not_leave_the_web_folder(make_kit) -> None:
    kit = await make_kit()
    for path in ("/static/..%2f..%2fetc%2fpasswd", "/static/../conftest.py", "/static/nothing.js"):
        r = await kit.client.get(path)
        assert r.status == 404, path


async def test_missing_page_is_a_clear_503(make_kit, web_dir: Path) -> None:
    (web_dir / "stage.html").unlink()
    kit = await make_kit()
    r = await kit.client.get("/stage")
    assert r.status == 503


async def test_lan_client_needs_the_token(make_kit) -> None:
    kit = await make_kit(remote_ip="192.168.1.50")
    assert (await kit.client.get("/")).status == 403
    assert (await kit.client.get("/api/health")).status == 403
    assert (await kit.client.get("/?t=wrong")).status == 403
    with pytest.raises(Exception):  # noqa: B017 - the handshake is refused with 403
        await kit.client.ws_connect("/ws")

    r = await kit.client.get(f"/?t={TOKEN}", allow_redirects=False)
    assert r.status == 303 and r.headers["Location"] == "/"
    assert net.COOKIE in r.cookies and r.cookies[net.COOKIE]["httponly"]
    # The client now holds the cookie: pages and the WebSocket work without the token.
    assert (await kit.client.get("/")).status == 200
    ws, _, _ = await connect(kit)
    await ws.close()


async def test_loopback_needs_no_token(make_kit) -> None:
    kit = await make_kit()
    assert (await kit.client.get("/")).status == 200


async def test_other_web_sites_cannot_open_the_socket(make_kit) -> None:
    kit = await make_kit()
    with pytest.raises(Exception):  # noqa: B017
        await kit.client.ws_connect("/ws", headers={"Origin": "http://evil.example"})
    host = f"{kit.client.host}:{kit.client.port}"
    ws = await kit.client.ws_connect("/ws", headers={"Origin": f"http://{host}"})
    assert (await recv(ws))["type"] == "hello"
    await ws.close()


async def test_a_dns_name_in_host_is_refused_even_from_loopback(make_kit) -> None:
    """DNS rebinding: a site whose name points at 127.0.0.1 must not count as local or same-origin."""
    kit = await make_kit()
    port = kit.client.port
    evil = f"attacker.example:{port}"
    for path in ("/", "/qr.svg", "/stage", "/api/health"):
        r = await kit.client.get(path, headers={"Host": evil})
        assert r.status == 403, path
    with pytest.raises(Exception):  # noqa: B017 - the handshake is refused with 403
        await kit.client.ws_connect("/ws", headers={"Host": evil, "Origin": f"http://{evil}"})
    assert kit.hub.state.history == [] and not kit.hub.state.listening
    for good in (f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"):
        assert (await kit.client.get("/", headers={"Host": good})).status == 200, good
        assert (await kit.client.get("/qr.svg", headers={"Host": good})).status == 200, good
    ws = await kit.client.ws_connect(
        "/ws", headers={"Host": f"localhost:{port}", "Origin": f"http://localhost:{port}"}
    )
    assert (await recv(ws))["type"] == "hello"
    await ws.close()


async def test_a_dns_name_in_host_is_refused_for_lan_clients_too(make_kit) -> None:
    kit = await make_kit(remote_ip="192.168.1.50")
    r = await kit.client.get(f"/?t={TOKEN}", headers={"Host": "attacker.example"}, allow_redirects=False)
    assert r.status == 403
    r = await kit.client.get(f"/?t={TOKEN}", headers={"Host": "192.168.1.2:8765"}, allow_redirects=False)
    assert r.status == 303


def test_net_helpers() -> None:
    t = net.new_token()
    assert len(t) >= 20 and net.token_ok(t, t)
    assert not net.token_ok(t + "x", t) and not net.token_ok(None, t) and not net.token_ok("", t)
    assert net.is_loopback("127.0.0.1") and net.is_loopback("::1") and net.is_loopback("::ffff:127.0.0.1")
    assert not net.is_loopback("192.168.1.2") and not net.is_loopback(None) and not net.is_loopback("x")
    assert net.phone_url("10.0.0.2", 8765, "abc") == "http://10.0.0.2:8765/?t=abc"
    assert net.qr_svg("http://10.0.0.2:8765/").lstrip().startswith(b"<?xml")
    address = net.lan_address()
    assert address is None or not net.is_loopback(address)
    assert net.all_local(["http://127.0.0.1:8081/v1", "http://localhost:1/", None])
    assert not net.all_local(["https://api.example.com/v1"])


# ---------------------------------------------------------------- the protocol


async def test_hello_then_state(make_kit) -> None:
    kit = await make_kit()
    _, hello, first = await connect(kit)
    assert hello["app"] == "One Letter" and hello["keyboard"] == "qwerty"
    assert [q["id"] for q in hello["quick"]] == ["yes", "no", "thanks", "hold", "sorry", "again"]
    assert set(hello["quick"][0]) == {"id", "label"}
    assert first["typed"] == [] and first["glasses"]["driver"] == "sim"


async def test_keys_word_backspace_and_suggestions(make_kit) -> None:
    kit = await make_kit()
    ws, _, _ = await connect(kit)
    s = await type_letters(ws, "iwl")
    assert [g["text"] for g in s["suggestions"]] == ["I would like.", "It want love.", "In will leave."]
    assert s["focus"] == {"row": "suggestions", "index": 0}
    assert s["stats"]["keys"] == 3

    await send(ws, {"type": "word", "text": "Tea"})
    s = await until(ws, lambda s: s["typed"] == ["i", "w", "l", "tea"] and not s["pending"])
    assert s["suggestions"][0]["words"] == ["i", "would", "like", "tea"]
    assert s["stats"]["keys"] == 6

    await send(ws, {"type": "backspace"})
    s = await until(ws, lambda s: s["typed"] == ["i", "w", "l"] and not s["pending"])
    assert s["suggestions"][0]["words"] == ["i", "would", "like"]

    await send(ws, {"type": "clear"})
    s = await until(ws, lambda s: s["typed"] == [])
    assert s["suggestions"] == []
    await ws.close()


async def test_correct_alt_and_choose(make_kit) -> None:
    kit = await make_kit()
    ws, _, _ = await connect(kit)
    await type_letters(ws, "iwlt")
    await send(ws, {"type": "correct", "suggestion": 0, "word": 1})
    s = await until(ws, lambda s: s["alternatives"] is not None and not s["alternatives"]["pending"])
    assert s["alternatives"]["options"] == ["want", "will"]
    assert s["focus"] == {"row": "alternatives", "index": 0}

    await send(ws, {"type": "alt", "index": 0})
    s = await until(ws, lambda s: s["typed"] == ["i", "want", "l", "t"] and not s["pending"])
    assert s["alternatives"] is None
    assert s["suggestions"][0]["words"] == ["i", "want", "like", "tea"]

    await send(ws, {"type": "choose", "index": 0})
    s = await until(ws, lambda s: s["history"] and s["speaking"] is None)
    assert s["typed"] == [] and s["suggestions"] == []
    assert s["history"][-1]["who"] == "me" and s["history"][-1]["text"] == "I want like tea."
    assert s["stats"]["sentences"] == 1 and s["stats"]["chars_spoken"] == len("I want like tea.")
    assert kit.hub.speaker.said == ["I want like tea."]
    assert kit.hub.store.match(["i", "w", "l", "t"]) == [["i", "want", "like", "tea"]]
    assert any(isinstance(e, tuple) and e[0] == "mute" for e in kit.hub.listener.events)
    await ws.close()


async def test_heard_buttons_and_button(make_kit) -> None:
    kit = await make_kit()
    ws, _, _ = await connect(kit)
    await send(ws, {"type": "heard", "text": "Tea or coffee?"})
    s = await until(ws, lambda s: s["buttons"] is not None)
    assert s["buttons"] == {"kind": "choice", "options": ["tea", "coffee"]}
    assert s["focus"] == {"row": "buttons", "index": 0}
    assert s["heard"]["text"] == "Tea or coffee?" and s["history"][-1]["who"] == "other"

    await send(ws, {"type": "button", "index": 1})
    s = await until(ws, lambda s: s["speaking"] is None and len(s["history"]) == 2)
    assert kit.hub.speaker.said == ["Coffee"] and s["buttons"] is None
    await ws.close()


async def test_heard_while_typing_reruns_suggestions(make_kit) -> None:
    kit = await make_kit()
    ws, _, _ = await connect(kit)
    await type_letters(ws, "iw")
    before = len([c for c in kit.hub.engine.calls if c[0] == "suggest"])
    await send(ws, {"type": "heard", "text": "Do you want tea?"})
    await until(ws, lambda s: s["buttons"] is not None and not s["pending"])
    assert len([c for c in kit.hub.engine.calls if c[0] == "suggest"]) == before + 1
    await ws.close()


async def test_quick_reply(make_kit) -> None:
    kit = await make_kit()
    ws, _, _ = await connect(kit)
    await send(ws, {"type": "quick", "id": "hold"})
    await until(ws, lambda s: s["stats"]["sentences"] == 1 and s["speaking"] is None)
    assert kit.hub.speaker.said == ["One moment, please."]
    assert kit.hub.store.match(["o", "m", "p"]) == [["one", "moment", "please"]]
    await ws.close()


async def test_hold_keeps_what_is_being_typed(make_kit) -> None:
    kit = await make_kit()
    ws, _, _ = await connect(kit)
    for letter in "iwlt":
        await send(ws, {"type": "key", "letter": letter})
    await until(ws, lambda s: len(s["suggestions"]) == 3 and not s["pending"])
    await send(ws, {"type": "quick", "id": "hold"})
    s = await until(ws, lambda s: s["stats"]["sentences"] == 1 and s["speaking"] is None)
    assert s["typed"] == ["i", "w", "l", "t"] and len(s["suggestions"]) == 3
    await send(ws, {"type": "quick", "id": "yes"})
    s = await until(ws, lambda s: s["stats"]["sentences"] == 2 and s["speaking"] is None)
    assert s["typed"] == [] and s["suggestions"] == []
    await ws.close()


async def test_nav_first_press_only_focuses_then_ok_speaks(make_kit) -> None:
    kit = await make_kit()
    ws, _, _ = await connect(kit)
    await send(ws, {"type": "heard", "text": "Are you cold?"})
    await until(ws, lambda s: s["buttons"] == {"kind": "yes_no", "options": ["yes", "no"]})
    await send(ws, {"type": "nav", "dir": "right"})
    s = await until(ws, lambda s: s["focus"] == {"row": "buttons", "index": 1})
    await send(ws, {"type": "nav", "dir": "down"})
    s = await until(ws, lambda s: s["focus"]["row"] == "quick")
    await send(ws, {"type": "nav", "dir": "up"})
    await until(ws, lambda s: s["focus"] == {"row": "buttons", "index": 1})
    await send(ws, {"type": "nav", "dir": "ok"})
    s = await until(ws, lambda s: s["stats"]["sentences"] == 1)
    assert kit.hub.speaker.said == ["No"]
    # After speaking nothing is focused; the first ok only shows the focus.
    await send(ws, {"type": "nav", "dir": "ok"})
    s = await until(ws, lambda s: s["focus"] is not None)
    assert s["focus"] == {"row": "quick", "index": 0} and kit.hub.speaker.said == ["No"]
    await ws.close()


async def test_glasses_tap_and_remote_go_through_nav(make_kit) -> None:
    kit = await make_kit()
    ws, _, _ = await connect(kit)
    glasses = kit.hub.glasses
    assert glasses.started and glasses.handler is not None
    glasses.handler("ok")  # first press focuses quick[0]
    await until(ws, lambda s: s["focus"] == {"row": "quick", "index": 0})
    kit.hub.nav("right")
    await until(ws, lambda s: s["focus"] == {"row": "quick", "index": 1})
    kit.hub.nav("sideways")  # ignored
    await ws.close()


async def test_listen_toggle_and_microphone(make_kit) -> None:
    kit = await make_kit()
    ws, _, _ = await connect(kit)
    await send(ws, {"type": "listen", "on": True})
    await until(ws, lambda s: s["listening"])
    await asyncio.sleep(0.05)
    assert "start" in kit.hub.listener.events
    await kit.hub.heard("  Would you like   some water?  ")
    s = await until(ws, lambda s: s["heard"] is not None)
    assert s["heard"]["text"] == "Would you like some water?"
    await kit.hub.heard("   ")  # nothing usable: ignored
    await send(ws, {"type": "listen", "on": False})
    await until(ws, lambda s: not s["listening"])
    await ws.close()


# ---------------------------------------------------------------- bad frames


@pytest.mark.parametrize(
    "frame",
    [
        "not json",
        "[1, 2]",
        '"key"',
        "null",
        '{"type": "explode"}',
        '{"type": "key", "letter": "ab"}',
        '{"type": "key", "letter": 7}',
        '{"type": "choose", "index": 5}',
        '{"type": "choose", "index": true}',
        '{"type": "nav", "dir": "sideways"}',
        '{"type": "heard", "text": ""}',
        '{"type": "word", "text": "two words"}',
        '{"letter": "a"}',
        json.dumps({"type": "speak", "text": "x" * (MAX_FRAME + 10)}),
    ],
)
async def test_bad_frames_get_an_error_and_the_connection_stays(make_kit, frame: str) -> None:
    kit = await make_kit()
    ws, _, _ = await connect(kit)
    other, _, _ = await connect(kit)
    await ws.send_str(frame)
    err = await recv(ws, "error")
    assert isinstance(err["message"], str) and err["message"]
    await send(ws, {"type": "key", "letter": "i"})
    await until(ws, lambda s: s["typed"] == ["i"])
    await until(other, lambda s: s["typed"] == ["i"])
    await ws.close()
    await other.close()


async def test_binary_frame_is_refused(make_kit) -> None:
    kit = await make_kit()
    ws, _, _ = await connect(kit)
    await ws.send_bytes(b'{"type": "key", "letter": "a"}')
    assert (await recv(ws, "error"))["message"] == "send text frames only"
    await ws.close()


async def test_broken_engine_does_not_break_the_hub(make_kit) -> None:
    kit = await make_kit()

    async def boom(*_: Any, **__: Any) -> list[Suggestion]:
        raise RuntimeError("model fell over")

    kit.hub.engine.suggest = boom
    ws, _, _ = await connect(kit)
    await send(ws, {"type": "key", "letter": "i"})
    s = await until(ws, lambda s: s["typed"] == ["i"] and not s["pending"])
    assert s["suggestions"] == []
    await ws.close()


# ---------------------------------------------------------------- effects: staleness, broadcast, glasses


async def test_superseded_suggestions_are_cancelled(make_kit) -> None:
    kit = await make_kit(delay=0.2)
    ws, _, _ = await connect(kit)
    for letter in "iwl":
        await send(ws, {"type": "key", "letter": letter})
    s = await until(ws, lambda s: not s["pending"] and s["suggestions"], timeout=3.0)
    assert s["typed"] == ["i", "w", "l"]
    assert s["suggestions"][0]["words"] == ["i", "would", "like"]
    await ws.close()


async def test_every_page_gets_the_state(make_kit) -> None:
    kit = await make_kit()
    pages = [await connect(kit) for _ in range(3)]
    await send(pages[0][0], {"type": "key", "letter": "c"})
    for ws, _, _ in pages:
        s = await until(ws, lambda s: s["typed"] == ["c"])
        assert s["version"] >= 1
    for ws, _, _ in pages:
        await ws.close()


async def test_glasses_refresh_at_most_three_times_a_second(make_kit) -> None:
    kit = await make_kit()
    ws, _, _ = await connect(kit)
    for _ in range(4):
        for letter in "iwl":
            await send(ws, {"type": "key", "letter": letter})
        await send(ws, {"type": "clear"})
    await send(ws, {"type": "key", "letter": "c"})
    s = await until(ws, lambda s: s["typed"] == ["c"] and not s["pending"])
    await asyncio.sleep(0.8)
    shown = kit.hub.glasses.shown
    assert shown, "the glasses were never updated"
    gaps = [b[0] - a[0] for a, b in zip(shown, shown[1:], strict=False)]
    assert all(g >= 0.3 for g in gaps), gaps
    assert shown[-1][1] == plain_render(kit.hub.state, 38, 5)
    assert s["glasses"]["connected"] is True and isinstance(s["glasses"]["lines"], list)
    await ws.close()


async def test_clean_shutdown_stops_devices_and_closes_pages(make_kit) -> None:
    kit = await make_kit(delay=5.0)
    ws, _, _ = await connect(kit)
    await send(ws, {"type": "key", "letter": "i"})
    await until(ws, lambda s: s["pending"])
    hub = kit.hub
    await kit.client.close()
    assert hub.glasses.stopped
    assert "stop" in hub.listener.events
    assert all(t.done() for t in hub.tasks.values()) and not hub.background
    msg = await asyncio.wait_for(ws.receive(), 2.0)
    assert msg.type in (WSMsgType.CLOSE, WSMsgType.CLOSED, WSMsgType.CLOSING)


class TimedSpeaker:
    """Like tts.Speaker: say() takes on_start and calls it with the audio length just before playback."""

    def __init__(self) -> None:
        self.said: list[str] = []

    async def say(self, said: str, on_start=None) -> float:
        self.said.append(said)
        if on_start is not None:
            on_start(1.25)
        return 1.25


async def test_speaker_on_start_mutes_for_the_audio_length(make_kit) -> None:
    kit = await make_kit()
    kit.hub.speaker = TimedSpeaker()
    ws, _, _ = await connect(kit)
    await send(ws, {"type": "quick", "id": "yes"})
    await until(ws, lambda s: s["stats"]["sentences"] == 1 and s["speaking"] is None, timeout=3.0)
    assert kit.hub.speaker.said == ["Yes."]
    assert ("mute", 1.25) in kit.hub.listener.events
    await ws.close()


# ---------------------------------------------------------------- typing pauses, the speech queue


async def test_quick_typing_asks_the_model_only_after_a_pause(make_kit) -> None:
    kit = await make_kit(delay=0.2)
    ws, _, _ = await connect(kit)
    for letter in "iwlct":
        await send(ws, {"type": "key", "letter": letter})
        await asyncio.sleep(0.05)  # quicker than the pause, slower than a task needs to start
    s = await until(ws, lambda s: s["typed"] == list("iwlct") and not s["pending"] and s["suggestions"], 3.0)
    assert s["suggestions"][0]["words"] == ["i", "would", "like", "coffee", "tea"]
    calls = [c[1] for c in kit.hub.engine.calls if c[0] == "suggest"]
    # The first key may start a round at once; the letters after it wait for the pause, so only the last runs.
    assert 1 <= len(calls) <= 2, calls
    assert calls[-1] == list("iwlct")
    await ws.close()


class HeldSpeaker:
    """say() blocks until released, as a long sentence would."""

    def __init__(self) -> None:
        self.said: list[str] = []
        self.release = asyncio.Event()

    async def say(self, said: str) -> float:
        self.said.append(said)
        await self.release.wait()
        return 0.0


async def test_speech_queue_is_bounded(make_kit) -> None:
    speaker = HeldSpeaker()
    kit = await make_kit(speaker=speaker)
    ws, _, _ = await connect(kit)
    for n in range(10):
        await send(ws, {"type": "speak", "text": f"flood sentence number {n}"})
    await send(ws, {"type": "key", "letter": "a"})  # frames are handled in order: all ten speaks are done
    await until(ws, lambda s: s["typed"] == ["a"])
    hub = kit.hub
    assert hub._speaking_count == MAX_QUEUED_SPEECH
    first = [f"flood sentence number {n}" for n in range(MAX_QUEUED_SPEECH)]
    assert [t.text for t in hub.state.history] == first
    speaker.release.set()
    await until(ws, lambda s: s["speaking"] is None and s["stats"]["sentences"] == MAX_QUEUED_SPEECH)
    assert speaker.said == [f"flood sentence number {n}" for n in range(MAX_QUEUED_SPEECH)]
    # Once the voice has caught up, speaking works again.
    await send(ws, {"type": "speak", "text": "again"})
    await until(ws, lambda s: s["stats"]["sentences"] == MAX_QUEUED_SPEECH + 1 and s["speaking"] is None)
    assert speaker.said[-1] == "again"
    await ws.close()


# ---------------------------------------------------------------- a page that stops reading


async def _raw_socket_that_never_reads(host: str, port: int) -> asyncio.StreamWriter:
    import socket

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
    sock.setblocking(False)
    await asyncio.get_running_loop().sock_connect(sock, (host, port))
    reader, writer = await asyncio.open_connection(sock=sock)
    writer.write(
        (
            f"GET /ws HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\nSec-WebSocket-Version: 13\r\n\r\n"
        ).encode()
    )
    head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 2.0)
    assert head.startswith(b"HTTP/1.1 101"), head
    return writer  # and from here on nothing is read


async def test_a_page_that_stops_reading_does_not_stop_the_broadcast(make_kit, monkeypatch, caplog) -> None:
    monkeypatch.setattr(hub_module, "SEND_TIMEOUT", 0.3)
    big = "x" * 200_000

    def render(st, width, lines):  # a large state frame fills the dead page's buffers quickly
        return [big, str(st.version)]

    kit = await make_kit(render=render)
    hub = kit.hub
    healthy, _, _ = await connect(kit)
    dead = await _raw_socket_that_never_reads(kit.client.host, kit.client.port)

    async def drain() -> None:
        while True:
            await healthy.receive()

    reading = asyncio.ensure_future(drain())
    caplog.set_level("INFO", logger="oneletter.hub")
    loop = asyncio.get_running_loop()
    end = loop.time() + 15.0
    while "dropping a page" not in caplog.text:
        assert loop.time() < end, "the dead page was never dropped"
        hub.changed()
        await asyncio.sleep(0.02)
    reading.cancel()
    with pytest.raises(asyncio.CancelledError):
        await reading

    assert not hub._loops[0].done(), hub._loops[0]
    await send(healthy, {"type": "key", "letter": "q"})
    s = await until(healthy, lambda s: s["typed"] == ["q"], timeout=5.0)
    assert s["glasses"]["lines"][1] == str(s["version"])
    dead.close()
    await healthy.close()


# ---------------------------------------------------------------- the scene for the Glassly driver


class SceneGlasses(FakeGlasses):
    def __init__(self) -> None:
        super().__init__()
        self.scenes: list[list[dict]] = []

    async def show_scene(self, scene: list[dict]) -> None:
        self.scenes.append(list(scene))


async def test_scene_is_computed_and_sent_to_a_driver_that_draws_scenes(make_kit) -> None:
    glasses = SceneGlasses()
    kit = await make_kit(glasses=glasses)
    ws, _, _ = await connect(kit)
    await send(ws, {"type": "heard", "text": "Tea or coffee?"})
    await until(ws, lambda s: s["buttons"] is not None)
    await asyncio.sleep(0.8)  # the glasses refresh at most three times a second
    expected = render_scene(kit.hub.state)
    assert kit.hub.state.glasses["scene"] == expected
    assert glasses.scenes and glasses.scenes[-1] == expected
    assert any(item.get("text") == "Tea or coffee?" for item in expected if item["t"] == "text")
    assert glasses.shown[-1][1] == kit.hub.state.glasses["lines"]  # show(lines) is still called
    count = len(glasses.scenes)
    kit.hub.changed()  # nothing changed: the scene is not sent again
    await asyncio.sleep(0.5)
    assert len(glasses.scenes) == count
    await ws.close()


async def test_text_only_driver_still_gets_lines_and_the_state_holds_the_scene(make_kit) -> None:
    kit = await make_kit()
    ws, _, _ = await connect(kit)
    await send(ws, {"type": "key", "letter": "i"})
    await until(ws, lambda s: s["typed"] == ["i"] and not s["pending"])
    await asyncio.sleep(0.5)
    assert kit.hub.state.glasses["scene"] == render_scene(kit.hub.state)
    assert kit.hub.glasses.shown[-1][1] == kit.hub.state.glasses["lines"]
    await ws.close()


class BrokenGlasses(FakeGlasses):
    async def start(self) -> None:
        raise OSError("no Bluetooth adapter")


async def test_glasses_that_fail_to_start_are_replaced_by_the_simulator(make_kit, caplog) -> None:
    caplog.set_level("WARNING", logger="oneletter.hub")
    broken = BrokenGlasses()
    kit = await make_kit(glasses=broken)
    ws, _, _ = await connect(kit)
    for _ in range(200):  # the driver is started in the background at start-up
        if isinstance(kit.hub.glasses, SimGlasses):
            break
        await asyncio.sleep(0.01)
    assert isinstance(kit.hub.glasses, SimGlasses)
    s = json.loads(kit.hub.state_message())["state"]
    assert s["glasses"]["driver"] == "sim" and s["glasses"]["connected"] is True
    assert broken.stopped
    assert len([r for r in caplog.records if "did not start" in r.getMessage()]) == 1
    kit.hub.glasses.tap("ok")  # taps on the stand-in reach nav: the first press focuses quick[0]
    await until(ws, lambda s: s["focus"] == {"row": "quick", "index": 0})
    await ws.close()
