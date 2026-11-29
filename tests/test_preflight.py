"""tools/preflight.py against fake servers, a fake /proc, fake power supplies and fake ufw files: one line per
item, the right status for each state, a non-zero exit on FAIL, the pairing code never shown, and every
check bounded in time."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import socket
import sys
import time
import wave
from datetime import datetime
from pathlib import Path

import pytest
from aiohttp import web

from oneletter.phrases import PhraseStore

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("preflight", ROOT / "tools" / "preflight.py")
assert _spec and _spec.loader
pf = importlib.util.module_from_spec(_spec)
sys.modules["preflight"] = pf
_spec.loader.exec_module(pf)

TOKEN = "Zq8_preflightTestCode-0123"  # noqa: S105 - a made-up pairing code for the fake hub
LOCAL_ONLY = "sentence,buttons,recogniser,hub,glasses,phone,voice"  # items that need no server
LAN = "127.0.0.2"  # stands in for the laptop's network address (any 127/8 address is on loopback)


def free_port(host: str = "127.0.0.1") -> int:
    with socket.socket() as s:
        s.bind((host, 0))
        return s.getsockname()[1]


def hub_state(
    driver: str = "g1cfw", connected: bool = True, sentence: str | None = "initials-expand"
) -> dict:
    return {
        "services": {
            "sentence_model": sentence,
            "buttons_model": "quick-replies",
            "stt": "whisper.cpp server",
            "tts": "Gradium Phonon (phonon-31m-en)",
            "offline": True,
        },
        "glasses": {"driver": driver, "connected": connected, "lines": [], "scene": []},
    }


class FakeVoice:
    name = "espeak"
    label = "fake voice"

    def available(self) -> bool:
        return True

    async def synthesize(self, text: str, voice: str, wav: Path) -> None:
        with wave.open(str(wav), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes(b"\0\0" * 8000)


class World:
    """Fake servers and fake system files for one test."""

    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        self.port = free_port()
        self.ports = {k: free_port() for k in ("sentence", "buttons", "stt")}
        self.adapters = {
            "sentence": [{"id": 0, "path": "gguf/initials-expand-4b-lora-f16.gguf", "scale": 1.0}],
            "buttons": [{"id": 0, "path": "gguf/quick-replies-0.8b-lora-f16.gguf", "scale": 1.0}],
        }
        self.slow: set[str] = set()
        self.state = hub_state()
        self.ws_frames_in: list[str] = []
        self.lan_requests: list[dict] = []
        self.runners: list[web.AppRunner] = []
        self.proc = tmp / "proc"
        (self.proc / "net").mkdir(parents=True)
        self.listen("all")
        self.route(default=False)
        self.power = tmp / "power"
        self.battery(capacity=80, status="Discharging", charger=False, power=20e6, energy=40e6)
        self.ufw = tmp / "ufw"
        self.ufw.mkdir()
        self.ufw_default = tmp / "ufw-default"
        self.firewall(enabled=True, rules=f"### tuple ### allow tcp {self.port} 0.0.0.0/0 any 0.0.0.0/0 in\n")
        self.state_dir = tmp / "state"
        self.state_dir.mkdir(mode=0o700)
        code = self.state_dir / "pairing-token"
        code.write_text(TOKEN + "\n")
        code.chmod(0o600)
        self.store = tmp / "phrases.sqlite"
        self.config = tmp / "config.toml"
        self.write_config()
        self.lan: str | None = LAN
        self.probe = ("127.0.0.1", free_port())  # nothing listens there: the "internet" never answers

    def write_config(self, **extra: str) -> None:
        p = self.ports
        lines = [
            "[hub]",
            f"port = {self.port}",
            "lan = true",
            "[store]",
            f'path = "{self.store}"',
            "[sentence]",
            f'base_url = "http://127.0.0.1:{p["sentence"]}/v1"',
            "[buttons]",
            f'base_url = "http://127.0.0.1:{p["buttons"]}/v1"',
            "[stt]",
            f'server = "http://127.0.0.1:{p["stt"]}"',
            "[tts]",
            'backend = "espeak"',
            "[glasses]",
            'driver = "g1cfw"',
        ]
        for key, value in extra.items():
            lines.append(f"# {key}")
            lines.append(value)
        self.config.write_text("\n".join(lines) + "\n")

    def listen(self, where: str) -> None:
        addr = {"all": "00000000", "loopback": "0100007F"}[where]
        row = f"   0: {addr}:{self.port:04X} 00000000:0000 0A 00000000:00000000 00:00000000 00000000 1000 0 1"
        (self.proc / "net" / "tcp").write_text("  sl  local_address rem_address   st\n" + row + "\n")

    def route(self, default: bool) -> None:
        head = "Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\n"
        row = "eth9\t00000000\t0101A8C0\t0003\t0\t0\t600\t00000000\n" if default else ""
        local = "eth9\t0001A8C0\t00000000\t0001\t0\t0\t600\t00FFFFFF\n"
        (self.proc / "net" / "route").write_text(head + row + local)

    def battery(self, *, capacity: int, status: str, charger: bool, power: float, energy: float) -> None:
        bat, ac = self.power / "BAT1", self.power / "ACAD"
        for d in (bat, ac):
            d.mkdir(parents=True, exist_ok=True)
        for name, value in {
            "type": "Battery",
            "capacity": str(capacity),
            "status": status,
            "power_now": str(int(power)),
            "energy_now": str(int(energy)),
        }.items():
            (bat / name).write_text(value + "\n")
        (ac / "type").write_text("Mains\n")
        (ac / "online").write_text("1\n" if charger else "0\n")

    def firewall(self, *, enabled: bool, rules: str | None, policy: str = "DROP") -> None:
        (self.ufw / "ufw.conf").write_text(f"ENABLED={'yes' if enabled else 'no'}\n")
        user = self.ufw / "user.rules"
        if rules is None:
            user.unlink(missing_ok=True)
        else:
            user.write_text("*filter\n### RULES ###\n" + rules)
        self.ufw_default.write_text(f'DEFAULT_INPUT_POLICY="{policy}"\n')

    def env(self) -> object:
        return pf.Env(
            proc=self.proc,
            power=self.power,
            ufw=self.ufw,
            ufw_default=self.ufw_default,
            state_dir=self.state_dir,
            probe=self.probe,
            now=lambda: datetime(2026, 11, 29, 10, 0, 0),
            lan_address=lambda: self.lan,
            unit_active=lambda unit: False,
            make_backend=lambda cfg: FakeVoice(),
            home=self.tmp,
        )

    # -------------------------------------------------------------- servers

    async def _serve(self, app: web.Application, host: str, port: int) -> None:
        runner = web.AppRunner(app)
        await runner.setup()
        await web.TCPSite(runner, host, port).start()
        self.runners.append(runner)

    def _model_app(self, key: str) -> web.Application:
        async def adapters(request: web.Request) -> web.Response:
            if key in self.slow:
                await asyncio.sleep(5)
            return web.json_response(self.adapters[key])

        app = web.Application()
        app.router.add_get("/lora-adapters", adapters)
        return app

    def _stt_app(self) -> web.Application:
        async def health(request: web.Request) -> web.Response:
            return web.json_response({"status": "ok"})

        app = web.Application()
        app.router.add_get("/health", health)
        return app

    def _hub_app(self, lan: bool) -> web.Application:
        async def health(request: web.Request) -> web.Response:
            if lan:
                seen = {"cookie": request.headers.get("Cookie"), "query": dict(request.query)}
                self.lan_requests.append(seen)
                if request.cookies.get("oneletter_pair") != TOKEN:
                    return web.Response(status=403, text="Pair this device first\n")
            return web.json_response({"ok": True})

        async def ws(request: web.Request) -> web.WebSocketResponse:
            sock = web.WebSocketResponse()
            await sock.prepare(request)
            await sock.send_str(json.dumps({"type": "hello", "app": "One Letter"}))
            await sock.send_str(json.dumps({"type": "state", "state": self.state}))
            async for msg in sock:
                self.ws_frames_in.append(msg.data)
            return sock

        app = web.Application()
        app.router.add_get("/api/health", health)
        app.router.add_get("/ws", ws)
        return app

    async def start(self, *, models: bool = True, hub: bool = True) -> None:
        if models:
            for key in ("sentence", "buttons"):
                await self._serve(self._model_app(key), "127.0.0.1", self.ports[key])
            await self._serve(self._stt_app(), "127.0.0.1", self.ports["stt"])
        if hub:
            await self._serve(self._hub_app(lan=False), "127.0.0.1", self.port)
            await self._serve(self._hub_app(lan=True), LAN, self.port)

    async def stop(self) -> None:
        for runner in self.runners:
            await runner.cleanup()


@pytest.fixture
async def world(tmp_path: Path):
    w = World(tmp_path)
    yield w
    await w.stop()


async def run(world: World, capsys: pytest.CaptureFixture, *extra: str) -> tuple[int, dict[str, dict], str]:
    out_json = world.tmp / "result.json"
    code = await pf.amain(["--config", str(world.config), "--json", str(out_json), *extra], world.env())
    text = capsys.readouterr().out
    report = json.loads(out_json.read_text())
    return code, {i["name"]: i for i in report["items"]}, text


async def test_everything_ready_prints_one_line_per_item_and_exits_zero(world, capsys):
    await world.start()
    start = time.monotonic()
    code, items, text = await run(world, capsys, "--take", "run-3")
    assert time.monotonic() - start < 10
    assert code == 0, text
    assert list(items) == list(pf.ITEMS.values())
    assert all(i["status"] == "OK" for i in items.values()), text
    lines = text.splitlines()
    assert lines[0].startswith("preflight run-3 at 2026-11-29 10:00:00")
    assert len(lines) == 1 + len(pf.ITEMS) + 1
    assert "initials-expand-4b-lora-f16.gguf at scale 1.0" in items["sentence model"]["detail"]
    assert "quick-replies-0.8b-lora-f16.gguf" in items["buttons model"]["detail"]
    assert "sentences initials-expand" in items["hub"]["detail"]
    assert "glasses driver g1cfw" in items["hub"]["detail"]
    assert items["glasses"]["detail"] == "connected (g1cfw)"
    assert "wrote 0.5 s of audio" in items["voice"]["detail"]
    assert items["phrase store"]["detail"] == "~/phrases.sqlite: no file yet, 0 sentences"
    assert items["internet"]["detail"].startswith("absent")
    assert items["battery"]["detail"] == "80%, on battery, discharging, 120 min left at 20 W"
    assert items["clock"]["detail"] == "10:00: 210 min to the 13:30 deadline"
    assert f"http://{LAN}:{world.port}/ answers with the pairing code" in items["phone link"]["detail"]
    report = json.loads((world.tmp / "result.json").read_text())
    assert report["take"] == "run-3" and report["exit"] == 0 and report["counts"]["FAIL"] == 0


async def test_the_pairing_code_is_used_but_never_shown(world, capsys):
    await world.start()
    code, _, text = await run(world, capsys)
    assert code == 0
    assert TOKEN not in text
    assert TOKEN not in (world.tmp / "result.json").read_text()
    # One request without the code (refused) and one with it, as a cookie, never in the address.
    assert [r["cookie"] for r in world.lan_requests] == [None, f"oneletter_pair={TOKEN}"]
    assert all(not r["query"] for r in world.lan_requests)


async def test_the_hub_is_only_listened_to(world, capsys):
    await world.start()
    await run(world, capsys)
    assert world.ws_frames_in == []


async def test_nothing_running_fails_and_exits_one(world, capsys):
    code, items, text = await run(world, capsys)
    assert code == 1
    assert items["sentence model"]["status"] == "FAIL"
    assert "serve_gpu.sh <runtime dir> 4b" in items["sentence model"]["fix"]
    assert items["buttons model"]["status"] == "WARN"  # the built-in rules still answer
    assert items["recogniser"]["status"] == "FAIL"
    assert items["hub"]["status"] == "FAIL"
    assert items["glasses"]["detail"] == "cannot tell: the hub did not answer"
    assert items["phone link"]["status"] == "FAIL"
    assert "-> " in text


async def test_untouched_or_switched_off_adapter_fails(world, capsys):
    world.adapters["sentence"] = []
    world.adapters["buttons"][0]["scale"] = 0.0
    await world.start()
    code, items, _ = await run(world, capsys)
    assert code == 1
    assert "no adapter: the untouched model" in items["sentence model"]["detail"]
    assert "adapter off" in items["buttons model"]["detail"]


async def test_a_server_that_hangs_is_cut_off_in_time(world, capsys):
    world.slow.add("sentence")
    await world.start()
    start = time.monotonic()
    code, items, _ = await run(world, capsys)
    assert time.monotonic() - start < pf.HTTP_LIMIT + 2
    assert code == 1
    assert "TimeoutError" in items["sentence model"]["detail"]


def every_fail_has_a_fix(items: dict[str, dict]) -> bool:
    return all(i["fix"].strip() for i in items.values() if i["status"] == "FAIL")


async def test_every_failure_comes_with_a_fix(world, capsys):
    _, items, _ = await run(world, capsys)  # nothing running
    assert every_fail_has_a_fix(items), items
    world.adapters["sentence"] = []
    world.adapters["buttons"][0]["scale"] = 0.0
    world.slow.add("sentence")
    await world.start()
    _, items, _ = await run(world, capsys)
    assert any(i["status"] == "FAIL" for i in items.values())
    assert every_fail_has_a_fix(items), items


def test_a_check_that_times_out_or_breaks_still_gives_a_fix():
    async def slow() -> pf.Item:
        await asyncio.sleep(1)
        return pf.Item("x", pf.OK, "")

    async def broken() -> pf.Item:
        raise RuntimeError("boom")

    for work, limit in ((slow(), 0.01), (broken(), 1.0)):
        item = asyncio.run(pf._limited("x", work, limit))
        assert item.status == pf.FAIL and item.fix


async def test_two_adapters_on_at_once_warns(world, capsys):
    world.adapters["sentence"].append({"id": 1, "path": "gguf/other-lora-f16.gguf", "scale": 1.0})
    await world.start()
    _, items, _ = await run(world, capsys)
    assert items["sentence model"]["status"] == "WARN"
    assert "more than one adapter on" in items["sentence model"]["detail"]


async def test_a_second_adapter_at_scale_zero_is_fine(world, capsys):
    world.adapters["sentence"].append({"id": 1, "path": "gguf/other-lora-f16.gguf", "scale": 0.0})
    await world.start()
    _, items, _ = await run(world, capsys)
    assert items["sentence model"]["status"] == "OK"


@pytest.mark.parametrize(
    ("driver", "connected", "status", "detail"),
    [
        ("g1cfw", False, "WARN", "searching (g1cfw): not connected"),
        ("sim", False, "WARN", "absent: the g1cfw driver did not start, the simulator stands in"),
    ],
)
async def test_glasses_states(world, capsys, driver, connected, status, detail):
    world.state = hub_state(driver=driver, connected=connected)
    await world.start()
    _, items, _ = await run(world, capsys)
    assert items["glasses"]["status"] == status
    assert items["glasses"]["detail"] == detail


def test_glasses_absent_by_config_is_ok():
    cfg = pf.config.Config()
    item = pf.glasses_item(cfg, hub_state(driver="sim", connected=False), True)
    assert item.status == "OK" and item.detail.startswith("absent by config")


async def test_hub_without_a_sentence_model_warns(world, capsys):
    world.state = hub_state(sentence=None)
    await world.start()
    _, items, _ = await run(world, capsys)
    assert items["hub"]["status"] == "WARN"
    assert "only the user's own sentences" in items["hub"]["fix"]


async def test_a_used_phrase_store_warns_and_is_not_changed(world, capsys):
    store = PhraseStore(world.store)
    store.record(["the", "check", "please"], 1.0)
    store.record(["the", "check", "please"], 2.0)
    store.record(["yes"], 3.0)
    store.close()
    before = world.store.read_bytes()
    _, items, _ = await run(world, capsys, "--skip", "sentence,buttons,recogniser,hub,glasses,phone")
    assert items["phrase store"]["status"] == "WARN"
    assert "2 sentences (3 uses)" in items["phrase store"]["detail"]
    assert "--store :memory:" in items["phrase store"]["fix"]
    assert world.store.read_bytes() == before


async def test_skip_leaves_items_out(world, capsys):
    code, items, text = await run(world, capsys, "--skip", LOCAL_ONLY)
    assert code == 0
    assert set(items) == {"phrase store", "firewall", "internet", "battery", "clock"}
    assert "skipped: buttons, glasses, hub, phone, recogniser, sentence, voice" in text


def test_unknown_skip_name_is_an_error():
    with pytest.raises(SystemExit):
        pf.parse_args(["--skip", "everything"])


async def test_the_stale_phone_address_from_the_hub_printout_fails(world, capsys):
    await world.start()
    pid = world.proc / "4242"
    (pid / "fd").mkdir(parents=True)
    hub_cfg = world.tmp / "hubdir"
    hub_cfg.mkdir()
    (hub_cfg / "config.toml").write_text(world.config.read_text())
    (pid / "cmdline").write_bytes(b"\0".join([b".venv/bin/python", b"-m", b"oneletter", b"--config",
                                              b"config.toml", b"--lan", b""]))  # fmt: skip
    os.symlink(hub_cfg, pid / "cwd")
    log = world.tmp / "hub.log"
    log.write_text(f"09:30:00 INFO oneletter: phone address: http://192.0.2.7:{world.port}/?t={TOKEN}\n")
    os.symlink(log, pid / "fd" / "1")
    code = await pf.amain(["--skip", "sentence,buttons,recogniser,voice"], world.env())
    text = capsys.readouterr().out
    assert code == 1
    assert "settings from the running hub's config" in text
    assert f"the hub printed 192.0.2.7, but this laptop is now {LAN}" in text
    assert TOKEN not in text


async def test_hub_without_lan_mode_points_at_the_usb_link(world, capsys):
    world.config.write_text(world.config.read_text().replace("lan = true", "lan = false"))
    _, items, _ = await run(world, capsys, "--skip", "sentence,buttons,recogniser,hub,glasses,voice")
    assert items["phone link"]["status"] == "WARN"
    assert "adb reverse tcp:8765 tcp:8765" in items["phone link"]["fix"]


async def test_no_network_address_fails_the_phone_link(world, capsys):
    world.lan = None
    _, items, _ = await run(world, capsys, "--skip", "sentence,buttons,recogniser,hub,glasses,voice")
    assert items["phone link"]["status"] == "FAIL"
    assert "hotspot" in items["phone link"]["fix"]


async def test_internet_route_is_never_a_failure(world, capsys):
    world.route(default=True)
    listener = await asyncio.start_server(lambda r, w: w.close(), "127.0.0.1", 0)
    world.probe = ("127.0.0.1", listener.sockets[0].getsockname()[1])
    try:
        _, items, _ = await run(world, capsys, "--skip", LOCAL_ONLY)
    finally:
        listener.close()
    assert items["internet"]["status"] == "WARN"
    assert items["internet"]["detail"].startswith("present")
    world.probe = ("127.0.0.1", free_port())
    item = await pf.check_internet(world.env())
    assert item.status == "OK" and "did not answer" in item.detail


@pytest.mark.parametrize(
    ("enabled", "rules", "policy", "status", "words"),
    [
        (True, "### tuple ### allow tcp 8000:9000 0.0.0.0/0 any 0.0.0.0/0 in\n", "DROP", "OK", "anywhere"),
        (True, "### tuple ### allow tcp 8765 0.0.0.0/0 any 0.0.0.0/0 in_wlan7\n", "DROP", "WARN", "wlan7"),
        (True, "### tuple ### allow tcp 8765 0.0.0.0/0 any 127.0.0.0/8 in\n", "DROP", "OK", "127.0.0.0/8"),
        (True, "### tuple ### allow tcp 8765 0.0.0.0/0 any 10.0.0.0/8 in\n", "DROP", "WARN", "only from 10."),
        (True, "### tuple ### allow tcp 22 0.0.0.0/0 any 0.0.0.0/0 in\n", "DROP", "FAIL", "blocks port 8765"),
        (True, "### tuple ### deny tcp 8765 0.0.0.0/0 any 0.0.0.0/0 in\n", "DROP", "FAIL", "'deny'"),
        (True, "", "ACCEPT", "OK", "accepted by default"),
        (True, None, "DROP", "WARN", "cannot tell"),
        (False, "", "DROP", "OK", "no firewall active"),
    ],
)
def test_firewall(tmp_path, enabled, rules, policy, status, words):
    w = World(tmp_path)
    w.port = 8765
    w.listen("all")
    w.firewall(enabled=enabled, rules=rules, policy=policy)
    setup = pf.load_setup(w.env(), str(w.config))
    setup.port = 8765
    item = pf.check_firewall(setup, w.env())
    assert item.status == status, item
    assert words in item.detail, item


def test_firewall_loopback_only_and_other_firewalls(tmp_path):
    w = World(tmp_path)
    setup = pf.load_setup(w.env(), str(w.config))
    w.listen("loopback")
    assert "127.0.0.1" in pf.check_firewall(setup, w.env()).detail
    w.listen("all")
    w.firewall(enabled=False, rules="")
    env = w.env()
    env.unit_active = lambda unit: unit == "firewalld"
    item = pf.check_firewall(setup, env)
    assert item.status == "WARN" and item.detail.startswith("cannot tell: firewalld")


@pytest.mark.parametrize(
    ("capacity", "status", "charger", "power", "result", "words"),
    [
        (10, "Discharging", False, 20e6, "FAIL", "10%, on battery"),
        (60, "Discharging", True, 60e6, "WARN", "charger connected, discharging, 30 min"),
        (60, "Not charging", True, 0, "OK", "60%, charger connected, not charging"),
        (90, "Charging", True, 30e6, "OK", "90%, charger connected, charging"),
    ],
)
def test_battery(tmp_path, capacity, status, charger, power, result, words):
    w = World(tmp_path)
    w.battery(capacity=capacity, status=status, charger=charger, power=power, energy=30e6)
    item = pf.check_battery(w.env())
    assert item.status == result, item
    assert words in item.detail, item


def test_battery_from_current_and_charge(tmp_path):
    bat = tmp_path / "BAT0"
    bat.mkdir()
    values = {"type": "Battery", "capacity": "50", "status": "Discharging", "current_now": "2000000"}
    values |= {"charge_now": "3000000", "voltage_now": "15000000"}
    for name, value in values.items():
        (bat / name).write_text(value)
    env = pf.Env(power=tmp_path)
    assert pf.check_battery(env).detail == "50%, on battery, discharging, 90 min left at 30 W"


def test_clock_near_and_past_the_deadline():
    env = pf.Env(now=lambda: datetime(2026, 11, 29, 13, 10))
    assert pf.check_clock(env, "13:30").status == "WARN"
    env = pf.Env(now=lambda: datetime(2026, 11, 29, 13, 45))
    item = pf.check_clock(env, "13:30")
    assert item.status == "WARN" and "15 min past" in item.detail


def test_find_hub_reads_the_command_line(tmp_path):
    pid = tmp_path / "77"
    pid.mkdir()
    (pid / "cmdline").write_bytes(b"python\0-m\0oneletter\0--config\0c.toml\0--store\0:memory:\0")
    (tmp_path / "78").mkdir()
    (tmp_path / "78" / "cmdline").write_bytes(b"python\0-m\0http.server\0")
    found = pf.find_hub(pf.Env(proc=tmp_path))
    assert found is not None and found[0] == 77
    assert found[1] == ["--config", "c.toml", "--store", ":memory:"]
