"""oneletter/web/shared.js, run under Node with a stand-in WebSocket, window and clock."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

SHARED = Path(__file__).resolve().parent.parent / "oneletter" / "web" / "shared.js"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")

# Globals shared.js expects in a browser, plus a clock the scenario moves by hand.
HARNESS = r"""
let now = 0;
let timers = [];
let nextId = 1;
globalThis.setTimeout = (fn, ms) => {
  const id = nextId++; timers.push({ id, at: now + (ms || 0), fn }); return id;
};
globalThis.clearTimeout = (id) => { timers = timers.filter((t) => t.id !== id); };
globalThis.advance = (ms) => {
  const end = now + ms;
  for (;;) {
    timers.sort((a, b) => a.at - b.at || a.id - b.id);
    const t = timers[0];
    if (!t || t.at > end) break;
    timers.shift();
    now = t.at;
    t.fn();
  }
  now = end;
};
Math.random = () => 0.5;
globalThis.location = { protocol: 'http:', host: 'hub' };
globalThis.window = new EventTarget();
globalThis.document = new EventTarget();
document.visibilityState = 'visible';
globalThis.history = { pushState() {} };
globalThis.sockets = [];
class FakeSocket extends EventTarget {
  static OPEN = 1;
  constructor(url) {
    super(); this.url = url; this.readyState = 0; this.sent = []; this.closed = false; sockets.push(this);
  }
  send(data) { this.sent.push(data); }
  close() { this.closed = true; this.readyState = 3; }
  accept() { this.readyState = 1; this.dispatchEvent(new Event('open')); }
  reply(msg) { const ev = new Event('message'); ev.data = JSON.stringify(msg); this.dispatchEvent(ev); }
}
globalThis.WebSocket = FakeSocket;
const out = {};
globalThis.out = out;
const shared = await import('./shared.mjs');
"""


def run(tmp_path: Path, scenario: str) -> dict:
    shutil.copy(SHARED, tmp_path / "shared.mjs")
    script = tmp_path / "scenario.mjs"
    script.write_text(HARNESS + scenario + "\nconsole.log(JSON.stringify(out));\n")
    done = subprocess.run([NODE, str(script)], cwd=tmp_path, capture_output=True, text=True, timeout=30)  # noqa: S603
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout.strip().splitlines()[-1])


CONNECT = """
const statuses = [];
const conn = shared.connect({ onStatus: (s) => statuses.push(s) });
out.statuses = statuses;
const first = sockets[0];
first.accept();
"""


def test_unanswered_send_drops_the_dead_link_and_reconnects(tmp_path: Path) -> None:
    out = run(
        tmp_path,
        CONNECT
        + """
out.firstSend = conn.send({ type: 'quick', id: 'yes' });
advance(2499);
out.openBeforeDeadline = conn.send({ type: 'quick', id: 'yes' });
advance(1);
out.closed = first.closed;
out.afterDrop = conn.send({ type: 'quick', id: 'yes' });
out.sentOnDeadSocket = first.sent.length;
advance(1000);
out.sockets = sockets.length;
""",
    )
    assert out["firstSend"] is True
    # A second tap must not push the deadline back.
    assert out["openBeforeDeadline"] is True
    assert out["closed"] is True
    assert out["afterDrop"] is False
    assert out["sentOnDeadSocket"] == 2
    assert out["statuses"][:3] == ["connecting", "open", "closed"]
    assert out["sockets"] == 2  # retried with a fresh socket


def test_an_answer_keeps_the_link(tmp_path: Path) -> None:
    out = run(
        tmp_path,
        CONNECT
        + """
conn.send({ type: 'key', key: 'i' });
advance(100);
first.reply({ type: 'state', state: {} });
advance(10000);
out.closed = first.closed;
out.again = conn.send({ type: 'key', key: 'w' });
advance(100);
first.reply({ type: 'error', message: 'no' });
advance(10000);
out.closedAfterError = first.closed;
""",
    )
    assert out["closed"] is False
    assert out["again"] is True
    assert out["closedAfterError"] is False
    assert out["statuses"] == ["connecting", "open"]


def test_a_normal_close_clears_the_deadline(tmp_path: Path) -> None:
    out = run(
        tmp_path,
        CONNECT
        + """
conn.send({ type: 'key', key: 'i' });
first.close();
first.dispatchEvent(new Event('close'));
advance(400);
const second = sockets[1];
second.accept();
advance(5000);
out.secondClosed = second.closed;
""",
    )
    # The deadline armed on the first socket must not drop the second one.
    assert out["secondClosed"] is False
    assert out["statuses"] == ["connecting", "open", "closed", "connecting", "open"]


def test_offline_shows_at_once(tmp_path: Path) -> None:
    out = run(
        tmp_path,
        CONNECT
        + """
window.dispatchEvent(new Event('offline'));
out.closed = first.closed;
out.send = conn.send({ type: 'key', key: 'i' });
""",
    )
    assert out["closed"] is True
    assert out["send"] is False
    assert out["statuses"] == ["connecting", "open", "closed"]


def test_bind_keys_passes_the_key_event(tmp_path: Path) -> None:
    out = run(
        tmp_path,
        """
const got = [];
shared.bindKeys((action, e) => got.push([action.dir, e && e.key]));
for (const key of [' ', 'Enter', 'ArrowLeft']) {
  const ev = new Event('keydown', { cancelable: true });
  ev.key = key;
  window.dispatchEvent(ev);
}
out.got = got;
""",
    )
    assert out["got"] == [["ok", " "], ["ok", "Enter"], ["left", "ArrowLeft"]]


REFUSED = """
globalThis.fetchCalls = [];
globalThis.fetch = (url) => {
  fetchCalls.push(url);
  return Promise.resolve({ status: globalThis.healthStatus });
};
const statuses = [];
const conn = shared.connect({ onStatus: (s) => statuses.push(s) });
out.statuses = statuses;
// The upgrade is refused: the socket closes without ever opening.
sockets[0].dispatchEvent(new Event('close'));
await Promise.resolve(); await Promise.resolve(); await Promise.resolve();
out.fetchCalls = fetchCalls;
"""


def test_a_refused_pairing_reports_unpaired(tmp_path: Path) -> None:
    out = run(tmp_path, "globalThis.healthStatus = 403;\n" + REFUSED)
    assert out["fetchCalls"] == ["/api/health"]
    assert out["statuses"] == ["connecting", "closed", "unpaired"]


def test_a_hub_that_is_down_is_only_closed(tmp_path: Path) -> None:
    out = run(tmp_path, "globalThis.healthStatus = 200;\n" + REFUSED)
    assert out["statuses"] == ["connecting", "closed"]


def test_a_dropped_open_link_does_not_ask_for_pairing(tmp_path: Path) -> None:
    out = run(
        tmp_path,
        "globalThis.fetchCalls = [];\n"
        "globalThis.fetch = (u) => { fetchCalls.push(u); return Promise.resolve({ status: 403 }); };\n"
        + CONNECT
        + """
first.dispatchEvent(new Event('close'));
await Promise.resolve();
out.fetchCalls = fetchCalls;
""",
    )
    assert out["fetchCalls"] == []


def test_is_letter_tells_letters_from_locked_words(tmp_path: Path) -> None:
    out = run(tmp_path, "out.r = ['i', 'I', 'A', 'a', 'we', '', null].map((t) => shared.isLetter(t));")
    assert out["r"] == [True, False, False, True, False, False, False]


def test_bind_keys_sends_pad_for_the_five_keys_and_nav_for_back_and_repeats(tmp_path: Path) -> None:
    out = run(
        tmp_path,
        """
const got = [];
shared.bindKeys((action) => got.push([action.type, action.dir]));
for (const [key, repeat] of [['ArrowUp', false], ['Enter', false], ['Backspace', false], ['ArrowLeft', true],
                             ['Enter', true]]) {
  const ev = new Event('keydown', { cancelable: true });
  ev.key = key;
  ev.repeat = repeat;
  window.dispatchEvent(ev);
}
out.got = got;
""",
    )
    # A held key repeats as nav only (it moves, it never answers); a held OK sends nothing more.
    assert out["got"] == [["pad", "up"], ["pad", "ok"], ["nav", "back"], ["nav", "left"]]


def test_pad_slots_and_five_way_match_the_reducer(tmp_path: Path) -> None:
    out = run(
        tmp_path,
        """
out.slots = [0, 1, 2, 3, 5, 6].map((n) => shared.padSlots(n));
const b = { kind: 'scale', options: ['one', 'none', 'two', 'three', 'four'] };
out.five = [
  shared.fiveWay({ buttons: b, typed: [], alternatives: null, focus: { row: 'buttons', index: 0 } }),
  shared.fiveWay({ buttons: b, typed: ['t'], alternatives: null, focus: null }),
  shared.fiveWay({ buttons: b, typed: [], alternatives: null, focus: { row: 'quick', index: 0 } }),
  shared.fiveWay({ buttons: { kind: 'open', options: [] }, typed: [], alternatives: null, focus: null }),
];
""",
    )
    from oneletter.state import pad_slots

    assert out["slots"] == [pad_slots(n) for n in (0, 1, 2, 3, 5, 6)]
    assert out["five"] == [True, False, False, False]
