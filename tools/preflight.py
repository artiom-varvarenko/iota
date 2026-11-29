"""Check everything a live demo needs, read-only, in under ten seconds. Run it before every run.

    uv run python tools/preflight.py                   # one line per item: OK, WARN or FAIL, and a fix
    uv run python tools/preflight.py --take final      # stamp the output with a name for this run
    uv run python tools/preflight.py --json out.json   # also write the result as JSON ("-": standard output)
    uv run python tools/preflight.py --skip voice,internet

It exits 1 when any item is FAIL, else 0. It reads the settings of the hub that is running (its command line
and config file, found in /proc), or `--config` when no hub runs. Items:

    sentence model, buttons model   one GET of llama.cpp's /lora-adapters each: the server answers, which
                                    adapter is loaded and at which scale (no text is generated)
    recogniser                      one GET of the whisper.cpp server's /health (no audio is sent)
    voice                           the configured voice writes one short WAV into a temporary folder;
                                    nothing is played
    hub                             /api/health, then the hub's state over /ws like a page that only
                                    listens (it sends no action): which models, voice and glasses driver
    phone link                      the phone address the hub printed, fetched from this laptop's own
                                    network address with the kept pairing code (refused without it)
    glasses                         connected, searching or absent, read from the hub's state (no
                                    Bluetooth, no waiting)
    phrase store                    where the user's sentences are kept and how many it holds (read-only)
    firewall                        whether the hub's port is open to the local network, from what can be
                                    read without root (ufw's rule files), else "cannot tell"
    internet                        is there a route out: the routing table, then one TCP connection
                                    attempt to a neutral address with a one-second limit (never FAIL)
    battery                         level, charger, minutes left at the present draw
    clock                           the time against the deadline (--deadline, default 13:30)

The pairing code is never printed or written; nothing is started, stopped or changed.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import ipaddress
import json
import logging
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import aiohttp

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from oneletter import __main__ as hubmain  # noqa: E402
from oneletter import config, net, tts  # noqa: E402
from oneletter.config import REPO_ROOT, Config  # noqa: E402

OK, WARN, FAIL = "OK", "WARN", "FAIL"
TOTAL_LIMIT = 9.0  # seconds for the whole run; every item has its own, shorter limit
HTTP_LIMIT = 1.5
WS_LIMIT = 2.0
VOICE_LIMIT = 6.0
PROBE_LIMIT = 1.0
PROBE = ("1.1.1.1", 443)  # a neutral public address; one connection attempt, nothing is sent over it
VOICE_TEXT = "Ready."
ITEMS = {
    "sentence": "sentence model",
    "buttons": "buttons model",
    "recogniser": "recogniser",
    "voice": "voice",
    "hub": "hub",
    "phone": "phone link",
    "glasses": "glasses",
    "store": "phrase store",
    "firewall": "firewall",
    "internet": "internet",
    "battery": "battery",
    "clock": "clock",
}
USB_FIX = "or use USB: `adb reverse tcp:8765 tcp:8765`, then the phone opens http://127.0.0.1:8765/"
AGAIN_FIX = "run it once more; if it repeats, check this item by hand (docs/hardware.md, Before a demo)"


@dataclass
class Item:
    name: str
    status: str
    detail: str
    fix: str = ""


def _systemd_active(unit: str) -> bool | None:
    """Whether a systemd unit runs (no root needed); None when that cannot be asked."""
    prog = shutil.which("systemctl")
    if prog is None:
        return None
    try:
        done = subprocess.run(  # noqa: S603 - fixed argument list, no shell
            [prog, "is-active", "--quiet", unit], timeout=1.0, check=False, capture_output=True
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.returncode == 0


@dataclass
class Env:
    """Where the outside world is read from; the tests point every field at fakes."""

    proc: Path = Path("/proc")
    power: Path = Path("/sys/class/power_supply")
    ufw: Path = Path("/etc/ufw")
    ufw_default: Path = Path("/etc/default/ufw")
    state_dir: Path | None = None  # the pairing code's folder; None = the app's own (net.state_dir())
    probe: tuple[str, int] = PROBE
    now: Callable[[], datetime] = datetime.now
    lan_address: Callable[[], str | None] = net.lan_address
    unit_active: Callable[[str], bool | None] = _systemd_active
    make_backend: Callable[[Any], Any] = tts.make_backend
    home: Path = field(default_factory=Path.home)


# ------------------------------------------------------------------ the running hub and its settings


@dataclass
class Setup:
    cfg: Config
    source: str  # where the settings came from, for the header line
    store: str
    lan: bool
    port: int
    log: Path | None = None  # the running hub's output file, for the phone address it printed
    pid: int | None = None


def _hub_args(cmdline: list[str]) -> list[str] | None:
    """The arguments after `-m oneletter`, or None when this is not the hub."""
    for i in range(len(cmdline) - 1):
        if cmdline[i] == "-m" and cmdline[i + 1] == "oneletter":
            return cmdline[i + 2 :]
    return None


def find_hub(env: Env) -> tuple[int, list[str], Path | None, Path | None] | None:
    """The running hub: pid, its arguments, its working folder and the file its output goes to."""
    own = os.getpid()
    try:
        entries = sorted(p for p in env.proc.iterdir() if p.name.isdigit() and int(p.name) != own)
    except OSError:
        return None
    for entry in entries:
        try:
            raw = (entry / "cmdline").read_bytes()
        except OSError:
            continue
        args = _hub_args([a.decode(errors="replace") for a in raw.split(b"\0") if a])
        if args is None:
            continue
        cwd = log = None
        with contextlib.suppress(OSError):
            cwd = Path(os.readlink(entry / "cwd"))
        with contextlib.suppress(OSError):
            target = Path(os.readlink(entry / "fd" / "1"))
            log = target if target.is_absolute() and target.is_file() else None
        return int(entry.name), args, cwd, log
    return None


def load_setup(env: Env, config_path: str | None) -> Setup:
    """The settings of the hub that runs (its --config, --lan, --port, --store), else --config or defaults."""
    found = find_hub(env)
    hub_args = None
    if found is not None:
        try:
            hub_args = hubmain.parse_args(found[1])
        except SystemExit:
            hub_args = None
    path = config_path
    source = "--config" if config_path else ""
    if not path and hub_args is not None and hub_args.config:
        cwd = found[2] if found is not None else None
        given = Path(hub_args.config).expanduser()
        path = str(given if given.is_absolute() or cwd is None else cwd / given)
        source = "the running hub's config"
    if not path and (REPO_ROOT / "config.toml").is_file():
        path, source = str(REPO_ROOT / "config.toml"), "config.toml"
    cfg = config.load(path) if path else config.Config()
    source = source or "built-in defaults"
    if hub_args is not None:
        if hub_args.lan:
            cfg.hub.lan = True
        if hub_args.port is not None:
            cfg.hub.port = hub_args.port
        hubmain.choose_store(cfg, hub_args)
    if found is None:
        source += " (no hub running)"
    return Setup(
        cfg=cfg,
        source=source,
        store=cfg.store.path,
        lan=cfg.hub.lan,
        port=cfg.hub.port,
        log=found[3] if found else None,
        pid=found[0] if found else None,
    )


def _shown_path(path: str, env: Env) -> str:
    home = str(env.home)
    return "~" + path[len(home) :] if path == home or path.startswith(home + os.sep) else path


def _hostport(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.hostname}:{parts.port}" if parts.port else str(parts.hostname)


# ------------------------------------------------------------------ the servers


def _server_root(base_url: str) -> str:
    root = base_url.rstrip("/")
    return root[:-3] if root.endswith("/v1") else root


async def check_model(
    session: aiohttp.ClientSession, name: str, base_url: str, enabled: bool, serve: str, missing: str
) -> Item:
    if not enabled:
        return Item(name, OK, "off in the config: the built-in rules answer")
    where = _hostport(base_url)
    fix = f"start it: models/runtime/serve_gpu.sh <runtime dir> {serve}"
    try:
        async with session.get(
            f"{_server_root(base_url)}/lora-adapters", timeout=aiohttp.ClientTimeout(total=HTTP_LIMIT)
        ) as r:
            status = r.status
            body = await r.json(content_type=None) if status == 200 else None
    except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
        return Item(name, missing, f"no answer at {where} ({type(exc).__name__})", fix)
    if status == 404:
        return Item(name, WARN, f"answers at {where}, but does not list its adapters", "")
    if status != 200 or not isinstance(body, list):
        return Item(name, FAIL, f"{where} answered HTTP {status}", fix)
    adapters = [a for a in body if isinstance(a, dict)]
    if not adapters:
        detail = f"answers at {where} with no adapter: the untouched model"
        return Item(name, FAIL, detail, f"{fix} (without NO_LORA)")
    shown = ", ".join(f"{Path(str(a.get('path', '?'))).name} at scale {a.get('scale', '?')}"
                      for a in adapters)  # fmt: skip
    on = [a for a in adapters if isinstance(a.get("scale"), int | float) and a["scale"] > 0]
    if not on:
        return Item(name, FAIL, f"answers at {where}, adapter off: {shown}", fix)
    if len(on) > 1:
        return Item(name, WARN, f"answers at {where}, more than one adapter on at once: {shown}",
                    f"restart it with one adapter: {fix[len('start it: '):]}")  # fmt: skip
    return Item(name, OK, f"answers at {where}, adapter {shown}")


async def check_recogniser(session: aiohttp.ClientSession, cfg: Config) -> Item:
    name = "recogniser"
    url = cfg.stt.server.rstrip("/")
    fix = "start it: models/runtime/serve_stt.sh <runtime dir> gpu"
    if not url:
        return Item(name, WARN, "no server in the config: every utterance starts the slow command", fix)
    where = _hostport(url)
    try:
        async with session.get(f"{url}/health", timeout=aiohttp.ClientTimeout(total=HTTP_LIMIT)) as r:
            status = r.status
    except (aiohttp.ClientError, TimeoutError) as exc:
        return Item(name, FAIL, f"no answer at {where} ({type(exc).__name__})", fix)
    if status == 503:
        return Item(name, WARN, f"{where} answers but is still loading its model", "wait a few seconds")
    if status >= 500:
        return Item(name, FAIL, f"{where} answered HTTP {status}", fix)
    listen = "on at start" if cfg.stt.enabled else "off at start (the phone's microphone toggle turns it on)"
    return Item(name, OK, f"answers at {where}; listening {listen}")


async def check_voice(cfg: Config, env: Env) -> Item:
    name = "voice"
    backend = env.make_backend(cfg.tts)
    if backend.name != cfg.tts.backend:
        return Item(
            name, WARN, f"{cfg.tts.backend} is not installed: {backend.label} would speak",
            "tools/setup_phonon.sh" if cfg.tts.backend == "phonon" else "install the configured voice",
        )  # fmt: skip
    with tempfile.TemporaryDirectory(prefix="preflight-") as folder:
        wav = Path(folder) / "ready.wav"
        start = time.perf_counter()
        try:
            await asyncio.wait_for(backend.synthesize(VOICE_TEXT, cfg.tts.voice, wav), VOICE_LIMIT)
            seconds = tts.wav_seconds(wav)
        except TimeoutError:
            return Item(name, FAIL, f"{backend.label} wrote nothing within {VOICE_LIMIT:.0f} s",
                        "try it alone: uv run python tools/say.py --no-play --no-cache Ready")  # fmt: skip
        except Exception as exc:  # noqa: BLE001 - any failure of the voice is the answer here
            return Item(name, FAIL, f"{backend.label} failed: {str(exc)[:120]}", "tools/say.py --no-play")
        took = time.perf_counter() - start
    if seconds <= 0:
        return Item(name, FAIL, f"{backend.label} wrote an empty WAV", "tools/say.py --no-play")
    return Item(name, OK, f"{backend.label} wrote {seconds:.1f} s of audio in {took:.2f} s (not played)")


async def read_hub(session: aiohttp.ClientSession, port: int) -> tuple[bool, dict | None, str]:
    """(/api/health ok, the state the pages get or None, why not). Sends no action."""
    base = f"http://127.0.0.1:{port}"
    try:
        async with session.get(f"{base}/api/health", timeout=aiohttp.ClientTimeout(total=HTTP_LIMIT)) as r:
            body = await r.json(content_type=None) if r.status == 200 else None
    except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
        return False, None, type(exc).__name__
    if not (isinstance(body, dict) and body.get("ok") is True):
        return False, None, "the health check did not say ok"
    try:
        async with asyncio.timeout(WS_LIMIT):
            async with session.ws_connect(f"ws://127.0.0.1:{port}/ws", autoping=True) as ws:
                async for msg in ws:
                    if msg.type != aiohttp.WSMsgType.TEXT:
                        break
                    frame = json.loads(msg.data)
                    if isinstance(frame, dict) and frame.get("type") == "state":
                        got = frame.get("state")
                        return True, got if isinstance(got, dict) else None, ""
    except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
        return True, None, f"no state over /ws ({type(exc).__name__})"
    return True, None, "no state over /ws"


def hub_item(ok: bool, state: dict | None, why: str, port: int) -> Item:
    fix = "start it: uv run python -m oneletter --config config.toml --lan"
    if not ok:
        return Item("hub", FAIL, f"no answer at 127.0.0.1:{port} ({why})", fix)
    if state is None:
        return Item("hub", WARN, f"health ok at 127.0.0.1:{port}, {why}", "")
    s = state.get("services") or {}
    g = state.get("glasses") or {}
    parts = [
        f"sentences {s.get('sentence_model') or 'none'}",
        f"buttons {s.get('buttons_model') or 'none'}",
        f"recogniser {s.get('stt') or 'none'}",
        f"voice {s.get('tts') or 'none'}",
        f"glasses driver {g.get('driver') or '?'}",
    ]
    detail = "answers; " + ", ".join(parts)
    if not s.get("sentence_model"):
        return Item("hub", WARN, detail, "the hub sees no sentence model: only the user's own sentences")
    if s.get("sentence_model") == "fake":
        return Item("hub", WARN, detail, "the hub runs with --fake-llm")
    return Item("hub", OK, detail)


def glasses_item(cfg: Config, state: dict | None, hub_ran: bool) -> Item:
    name = "glasses"
    if state is None:
        why = "the hub did not answer" if hub_ran else "the hub check was skipped"
        return Item(name, WARN, f"cannot tell: {why}", "")
    g = state.get("glasses") or {}
    driver = g.get("driver") or "?"
    if driver == "sim":
        if cfg.glasses.driver == "sim":
            return Item(name, OK, "absent by config: the stage page mirrors the display")
        return Item(
            name, WARN, f"absent: the {cfg.glasses.driver} driver did not start, the simulator stands in",
            "take the glasses out of the case and restart the hub (the stage mirror works meanwhile)",
        )  # fmt: skip
    if g.get("connected"):
        return Item(name, OK, f"connected ({driver})")
    return Item(name, WARN, f"searching ({driver}): not connected",
                "take them out of the case, near the laptop")  # fmt: skip


async def check_phone(session: aiohttp.ClientSession, setup: Setup, env: Env) -> tuple[Item, str | None]:
    """The phone address, from the laptop's own address, with and without the pairing code."""
    name, port = "phone link", setup.port
    if not setup.lan:
        return Item(name, WARN, "the hub is not in LAN mode: only this laptop can open it",
                    f"start the hub with --lan, {USB_FIX}"), None  # fmt: skip
    here = env.lan_address()
    if here is None:
        return Item(name, FAIL, "this laptop has no local network address",
                    f"join the phone's hotspot, {USB_FIX}"), None  # fmt: skip
    printed = _printed_host(setup.log)
    if printed is not None and printed != here:
        return Item(
            name, FAIL, f"the hub printed {printed}, but this laptop is now {here}: the QR code is stale",
            "restart the hub on this network (the code is kept; the phone scans the QR code once more)",
        ), None  # fmt: skip
    folder = env.state_dir if env.state_dir is not None else net.state_dir()
    token = net._readable_token(folder / net.TOKEN_FILE)
    if token is None:
        return Item(name, FAIL, "no pairing code is kept", "start the hub with --lan once"), None
    url = f"http://{here}:{port}/api/health"
    timeout = aiohttp.ClientTimeout(total=HTTP_LIMIT)
    try:
        async with session.get(url, timeout=timeout, allow_redirects=False) as r:
            without = r.status
        async with session.get(
            url, timeout=timeout, allow_redirects=False, headers={"Cookie": f"{net.COOKIE}={token}"}
        ) as r:
            with_code = r.status
    except (aiohttp.ClientError, TimeoutError) as exc:
        return Item(name, FAIL, f"http://{here}:{port}/ does not answer ({type(exc).__name__})",
                    "see the firewall line; the hub must listen on every address (--lan)"), token  # fmt: skip
    shown = f"http://{here}:{port}/"
    if with_code != 200:
        return Item(name, FAIL, f"{shown} refuses the kept pairing code (HTTP {with_code})",
                    "the hub runs with another code: scan the stage QR code again"), token  # fmt: skip
    if without != 403:
        return Item(name, WARN, f"{shown} answers, but also without the pairing code (HTTP {without})",
                    ""), token  # fmt: skip
    seen = "as printed by the hub" if printed else "the hub's printout not found"
    return Item(name, OK, f"{shown} answers with the pairing code, refuses without ({seen})"), token


_PHONE_LINE = re.compile(r"phone address: (http://\S+)")


def _printed_host(log: Path | None) -> str | None:
    """The host of the last phone address the hub wrote to its output file (the code is not kept)."""
    if log is None:
        return None
    try:
        with log.open("rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - 2_000_000))
            text = f.read().decode(errors="replace")
    except OSError:
        return None
    found = _PHONE_LINE.findall(text)
    if not found:
        return None
    return urlsplit(found[-1]).hostname


# ------------------------------------------------------------------ files on this laptop


def check_store(setup: Setup, env: Env) -> Item:
    name, path = "phrase store", setup.store
    fix = "for a clean run start the hub with --store :memory:"
    if path == ":memory:":
        return Item(name, OK, "in memory: empty at every hub start")
    shown = _shown_path(path, env)
    p = Path(path)
    if not p.is_file():
        return Item(name, OK, f"{shown}: no file yet, 0 sentences")
    try:
        db = sqlite3.connect(f"{p.resolve().as_uri()}?mode=ro", uri=True, timeout=0.5)
        try:
            n, uses = db.execute("SELECT COUNT(*), COALESCE(SUM(count), 0) FROM phrases").fetchone()
        finally:
            db.close()
    except sqlite3.Error as exc:
        return Item(name, WARN, f"{shown}: not readable ({exc})", "")
    if n:
        return Item(name, WARN, f"{shown}: {n} sentences ({uses} uses) said before, they rank first", fix)
    return Item(name, OK, f"{shown}: 0 sentences")


def _listening(proc: Path, port: int) -> set[str]:
    """'all', 'loopback' or 'other' for each socket listening on `port` (from /proc/net/tcp, tcp6)."""
    kinds: set[str] = set()
    for table in ("tcp", "tcp6"):
        try:
            lines = (proc / "net" / table).read_text().splitlines()[1:]
        except OSError:
            continue
        for line in lines:
            cols = line.split()
            if len(cols) < 4 or cols[3] != "0A":
                continue
            addr, _, hexport = cols[1].partition(":")
            if int(hexport, 16) != port:
                continue
            if set(addr) == {"0"}:
                kinds.add("all")
            elif addr in ("0100007F", "00000000000000000000000001000000"):
                kinds.add("loopback")
            else:
                kinds.add("other")
    return kinds


def _port_matches(spec: str, port: int) -> bool:
    if spec == "any":
        return True
    for part in spec.split(","):
        low, _, high = part.partition(":")
        try:
            if int(low) <= port <= int(high or low):
                return True
        except ValueError:
            continue
    return False


def ufw_rule(text: str, port: int) -> tuple[str, str, str] | None:
    """The first ufw rule for incoming tcp `port`: (action, source, interface or '')."""
    for line in text.splitlines():
        if not line.startswith("### tuple ###"):
            continue
        cols = line.split()[3:]
        if len(cols) < 7:
            continue
        action, proto, dport, _dst, _sport, src, direction = cols[:7]
        if not direction.startswith("in") or proto not in ("tcp", "any") or not _port_matches(dport, port):
            continue
        return action, src, direction.partition("_")[2]
    return None


def check_firewall(setup: Setup, env: Env) -> Item:
    name, port = "firewall", setup.port
    kinds = _listening(env.proc, port)
    if not kinds:
        return Item(name, WARN, f"cannot tell: nothing listens on port {port}", "start the hub")
    if kinds == {"loopback"}:
        return Item(name, WARN, f"the hub listens on 127.0.0.1:{port} only",
                    f"start it with --lan, {USB_FIX}")  # fmt: skip
    try:
        enabled = "ENABLED=yes" in (env.ufw / "ufw.conf").read_text()
    except OSError:
        enabled = False
    if not enabled:
        others = [u for u in ("firewalld", "nftables", "iptables") if env.unit_active(u)]
        if others:
            return Item(name, WARN, f"cannot tell: {', '.join(others)} runs and its rules need root", "")
        return Item(name, OK, f"no firewall active; port {port} listens on every address")
    try:
        rules = (env.ufw / "user.rules").read_text()
    except OSError:
        return Item(name, WARN, "cannot tell: ufw is on and its rules are not readable without root", "")
    try:
        policy = re.search(r'DEFAULT_INPUT_POLICY="?(\w+)', env.ufw_default.read_text())
    except OSError:
        policy = None
    rule = ufw_rule(rules, port)
    allow = f"sudo ufw allow {port}/tcp"
    if rule is None:
        if policy and policy.group(1).upper() == "ACCEPT":
            return Item(name, OK, f"ufw on, incoming accepted by default; port {port} open")
        if policy is None:
            return Item(name, WARN, f"cannot tell: ufw on, no rule for {port}, default unreadable", allow)
        return Item(name, FAIL, f"ufw blocks port {port}: no rule, incoming {policy.group(1)}", allow)
    action, src, iface = rule
    on = f" on {iface} only" if iface else ""
    if action != "allow":
        return Item(name, FAIL, f"ufw rule '{action}' for tcp {port}{on}", allow)
    if src in ("0.0.0.0/0", "any"):
        status = WARN if iface else OK
        return Item(name, status, f"ufw allows tcp {port} from anywhere{on}", allow if iface else "")
    here = env.lan_address()
    try:
        inside = here is not None and ipaddress.ip_address(here) in ipaddress.ip_network(src, strict=False)
    except ValueError:
        inside = False
    if inside and not iface:
        return Item(name, OK, f"ufw allows tcp {port} from {src}, which holds this laptop's network")
    return Item(name, WARN, f"ufw allows tcp {port} only from {src}{on}", allow)


def _default_route(proc: Path) -> bool:
    try:
        for line in (proc / "net" / "route").read_text().splitlines()[1:]:
            cols = line.split()
            if len(cols) > 3 and cols[1] == "00000000" and int(cols[3], 16) & 1:
                return True
    except (OSError, ValueError):
        pass
    try:
        for line in (proc / "net" / "ipv6_route").read_text().splitlines():
            cols = line.split()
            if len(cols) >= 10 and set(cols[0]) == {"0"} and cols[1] == "00" and cols[9] != "lo":
                return True
    except OSError:
        pass
    return False


async def check_internet(env: Env) -> Item:
    """Never FAIL: the app needs no internet; this is only for the "no internet" claim."""
    name = "internet"
    if not _default_route(env.proc):
        return Item(name, OK, "absent: no route out of the local network")
    host, port = env.probe
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(host, port), PROBE_LIMIT)
    except (OSError, TimeoutError):
        return Item(name, OK, f"a default route, but {host}:{port} did not answer within {PROBE_LIMIT:.0f} s")
    writer.close()
    with contextlib.suppress(Exception):
        await writer.wait_closed()
    return Item(name, WARN, f"present: {host}:{port} answered within {PROBE_LIMIT:.0f} s",
                "for a 'no internet' claim turn mobile data off on the hotspot phone")  # fmt: skip


def _read(path: Path) -> str | None:
    try:
        return path.read_text().strip()
    except OSError:
        return None


def _num(path: Path) -> float | None:
    raw = _read(path)
    try:
        return float(raw) if raw is not None else None
    except ValueError:
        return None


def check_battery(env: Env) -> Item:
    name = "battery"
    try:
        supplies = sorted(env.power.iterdir())
    except OSError:
        return Item(name, WARN, "cannot tell: no power supply information", "")
    bats = [s for s in supplies if _read(s / "type") == "Battery"]
    charger = any(_read(s / "type") != "Battery" and _read(s / "online") == "1" for s in supplies)
    if not bats:
        return Item(name, OK, "no battery: on mains power")
    bat = bats[0]
    level = _num(bat / "capacity")
    status = _read(bat / "status") or "Unknown"
    left, watts = None, None
    if (power := _num(bat / "power_now")) and (energy := _num(bat / "energy_now")) is not None:
        watts, left = power / 1e6, energy / power * 60
    elif (current := _num(bat / "current_now")) and (charge := _num(bat / "charge_now")) is not None:
        volts = (_num(bat / "voltage_now") or 0) / 1e6
        watts, left = (current / 1e6 * volts) or None, charge / current * 60
    pct = f"{level:.0f}%" if level is not None else "level unknown"
    plug = "charger connected" if charger else "on battery"
    detail = f"{pct}, {plug}, {status.lower()}"
    discharging = status == "Discharging"
    if discharging and left is not None:
        detail += f", {left:.0f} min left at {watts:.0f} W" if watts else f", {left:.0f} min left"
    low = level is not None and level < 15
    if low and not charger:
        return Item(name, FAIL, detail, "plug in the charger")
    if discharging and ((left is not None and left < 45) or (level is not None and level < 30)):
        fix = "a stronger charger, or stop other heavy jobs" if charger else "plug in the charger"
        return Item(name, WARN, detail, fix)
    return Item(name, OK, detail)


def check_clock(env: Env, deadline: str) -> Item:
    name = "clock"
    now = env.now()
    hour, _, minute = deadline.partition(":")
    due = now.replace(hour=int(hour), minute=int(minute or 0), second=0, microsecond=0)
    left = (due - now).total_seconds() / 60
    stamp = now.strftime("%H:%M")
    if left < 0:
        return Item(name, WARN, f"{stamp}: {-left:.0f} min past the {deadline} deadline", "")
    if left < 30:
        return Item(name, WARN, f"{stamp}: {left:.0f} min to the {deadline} deadline", "submit first")
    return Item(name, OK, f"{stamp}: {left:.0f} min to the {deadline} deadline")


# ------------------------------------------------------------------ running it


async def _limited(name: str, work: Awaitable[Item], limit: float) -> Item:
    try:
        return await asyncio.wait_for(work, limit)
    except TimeoutError:
        return Item(name, FAIL, f"no result within {limit:.1f} s", AGAIN_FIX)
    except Exception as exc:  # noqa: BLE001 - one broken check must not hide the others
        return Item(name, FAIL, f"the check itself failed: {type(exc).__name__}: {str(exc)[:100]}", AGAIN_FIX)


async def _sync(fn: Callable[..., Item], *args: Any) -> Item:
    return await asyncio.to_thread(fn, *args)


async def run_checks(setup: Setup, env: Env, skip: set[str], deadline: str) -> tuple[list[Item], str | None]:
    """Every item not skipped, in ITEMS order, and the pairing code if it was read (to scrub the output)."""
    cfg = setup.cfg
    out: dict[str, Item] = {}
    token: str | None = None
    async with aiohttp.ClientSession() as session:
        work: dict[str, Awaitable[Item]] = {}
        limit = {k: TOTAL_LIMIT - 0.5 for k in ITEMS}
        if "sentence" not in skip:
            work["sentence"] = check_model(
                session, ITEMS["sentence"], cfg.sentence.base_url, cfg.sentence.enabled, "4b", FAIL
            )
        if "buttons" not in skip:
            work["buttons"] = check_model(
                session, ITEMS["buttons"], cfg.buttons.base_url, cfg.buttons.enabled, "buttons", WARN
            )
        if "recogniser" not in skip:
            work["recogniser"] = check_recogniser(session, cfg)
        if "voice" not in skip:
            work["voice"] = check_voice(cfg, env)
            limit["voice"] = VOICE_LIMIT + 1.0

        async def hub_and_glasses() -> None:
            ok, state, why = (False, None, "")
            if "hub" not in skip:
                ok, state, why = await read_hub(session, setup.port)
                out["hub"] = hub_item(ok, state, why, setup.port)
            if "glasses" not in skip:
                out["glasses"] = glasses_item(cfg, state, "hub" not in skip)

        async def phone() -> None:
            nonlocal token
            item, token = await check_phone(session, setup, env)
            out["phone"] = item

        sides: list[Awaitable[None]] = []
        if not {"hub", "glasses"} <= skip:
            sides.append(asyncio.wait_for(hub_and_glasses(), HTTP_LIMIT + WS_LIMIT + 0.5))
        if "phone" not in skip:
            sides.append(asyncio.wait_for(phone(), 2 * HTTP_LIMIT + 0.5))
        for key, fn, args in (
            ("store", check_store, (setup, env)),
            ("firewall", check_firewall, (setup, env)),
            ("battery", check_battery, (env,)),
            ("clock", check_clock, (env, deadline)),
        ):
            if key not in skip:
                work[key] = _sync(fn, *args)
        if "internet" not in skip:
            work["internet"] = check_internet(env)

        keys = list(work)
        results = await asyncio.gather(
            *(_limited(ITEMS[k], work[k], limit[k]) for k in keys),
            *sides,
            return_exceptions=True,
        )
        for key, result in zip(keys, results[: len(keys)], strict=True):
            out[key] = result if isinstance(result, Item) else Item(ITEMS[key], FAIL, str(result), AGAIN_FIX)
    for key in ("hub", "glasses", "phone"):
        if key not in skip and key not in out:
            out[key] = Item(ITEMS[key], FAIL, "no result within the time limit", AGAIN_FIX)
    return [out[k] for k in ITEMS if k in out], token


def _scrub(text: str, token: str | None) -> str:
    return text.replace(token, "<code>") if token else text


def line(item: Item) -> str:
    fix = f"  -> {item.fix}" if item.fix else ""
    return f"{item.status:<4}  {item.name:<14}  {item.detail}{fix}"


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--config", help="config TOML (default: the running hub's, else config.toml)")
    p.add_argument("--take", metavar="ID", default="", help="a name for this run, stamped on the output")
    p.add_argument("--json", metavar="PATH", help="also write the result as JSON ('-' for standard output)")
    p.add_argument("--skip", default="", help=f"comma-separated items to leave out: {','.join(ITEMS)}")
    p.add_argument("--deadline", default="13:30", help="HH:MM the clock line counts down to (default 13:30)")
    args = p.parse_args(argv)
    args.skip = {s.strip() for s in args.skip.split(",") if s.strip()}
    unknown = args.skip - set(ITEMS)
    if unknown:
        p.error(f"unknown item(s) for --skip: {', '.join(sorted(unknown))}")
    if not re.fullmatch(r"([01]?\d|2[0-3]):[0-5]\d", args.deadline):
        p.error("--deadline must be HH:MM")
    args.take = "".join(ch for ch in args.take if ch.isprintable())[:64]
    return args


async def amain(argv: list[str] | None = None, env: Env | None = None) -> int:
    args = parse_args(argv)
    env = env or Env()
    started = time.perf_counter()
    when = env.now()
    try:
        setup = load_setup(env, args.config)
    except (OSError, ValueError) as exc:
        print(f"FAIL  config          {exc}  -> fix the config (see config.example.toml), or pass --config")
        return 1
    items, token = await run_checks(setup, env, args.skip, args.deadline)
    seconds = time.perf_counter() - started
    for item in items:
        item.detail, item.fix = _scrub(item.detail, token), _scrub(item.fix, token)
    counts = {s: sum(1 for i in items if i.status == s) for s in (OK, WARN, FAIL)}
    code = 1 if counts[FAIL] else 0
    take = f" {args.take}" if args.take else ""
    print(f"preflight{take} at {when.strftime('%Y-%m-%d %H:%M:%S')}, settings from {setup.source}")
    for item in items:
        print(line(item))
    skipped = f", skipped: {', '.join(sorted(args.skip))}" if args.skip else ""
    print(f"{counts[OK]} OK, {counts[WARN]} WARN, {counts[FAIL]} FAIL in {seconds:.1f} s{skipped}")
    if args.json:
        report = {
            "tool": "tools/preflight.py",
            "take": args.take or None,
            "time": when.isoformat(timespec="seconds"),
            "seconds": round(seconds, 2),
            "settings": setup.source,
            "items": [asdict(i) for i in items],
            "counts": counts,
            "skipped": sorted(args.skip),
            "exit": code,
        }
        text = _scrub(json.dumps(report, indent=2, ensure_ascii=False), token) + "\n"
        if args.json == "-":
            sys.stdout.write(text)
        else:
            Path(args.json).expanduser().write_text(text, encoding="utf-8")
    return code


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.ERROR, format="%(levelname)s %(name)s: %(message)s")
    return asyncio.run(amain(argv))


if __name__ == "__main__":
    raise SystemExit(main())
