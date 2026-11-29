"""Step-by-step check of Even Realities G1 glasses running Glassly's custom firmware (G1CFW).

Run it with the glasses on the wearer's head:

    uv run python tools/glasses_cfw_check.py                    # scan, connect, test screens, 20 s of taps
    uv run python tools/glasses_cfw_check.py --seconds 60       # listen for taps for a minute
    uv run python tools/glasses_cfw_check.py --imu 20           # print the three attitude words for 20 s
    uv run python tools/glasses_cfw_check.py --force-panel      # glasses lying on the table
    uv run python tools/glasses_cfw_check.py --scene-json f.json  # draw a draw list from a file
    uv run python tools/glasses_cfw_check.py --scan-only        # only list the arms Bluetooth sees
    uv run python tools/glasses_cfw_check.py --channel 47 --bench 20  # time 20 new screens and focus moves

Before you start: glasses out of the case (or at least the lid open) and the Glassly phone app closed.
On exit, also on Ctrl-C, the taps go back to the stock handler and both lenses are blanked.
See docs/glasses-glassly.md.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from oneletter import APP_NAME  # noqa: E402
from oneletter.glasses import cfwproto as p  # noqa: E402
from oneletter.glasses.g1cfw import (  # noqa: E402
    GESTURE_TABLE,
    Asleep,
    CfwLink,
    choose_pair,
    nav_for,
    parse_name,
    scan,
)
from oneletter.glasses.scene import render_scene  # noqa: E402
from oneletter.state import Buttons, Focus, Heard, Suggestion, new_state  # noqa: E402

NOT_FOUND = """\
No G1 arm was found. Check, in this order:
  1. The glasses are out of the case, or the lid is open (in the closed case they sleep).
  2. They are charged.
  3. The Glassly phone app is closed and the phone is not connected to them.
  4. This laptop's Bluetooth is on: `bluetoothctl show` must say "Powered: yes"."""

ONE_ARM = """\
Only the {side} arm of a pair was found{where}. The other arm may be asleep, out of range or held by the
phone. Carrying on with the {side} arm alone."""

ASLEEP = """\
The {side} arm connected but does not answer PING. The glasses are asleep in the closed case:
take them out of the case (or open the lid) and run this again."""


def step(title: str) -> None:
    print(f"\n== {title}", flush=True)


class Arm:
    def __init__(self, side: str, device: Any) -> None:
        self.side = side
        self.device = device
        self.client: Any = None
        self.link: CfwLink | None = None
        self.lost = False
        self.started = time.monotonic()
        self.imu = False
        self.last_scene: list[dict] | None = None  # what this arm's frame holds, for partial redraws

    def on_event(self, side: str, data: bytes) -> None:
        event = p.parse_input_event(data)
        t = time.monotonic() - self.started
        if event is not None:
            if event.kind == p.CLASS_GESTURE:
                nav = nav_for(side, event.code) or "-"
                print(f"  {t:7.2f}s  {side} arm  tap: {event.name:<12} -> nav {nav}", flush=True)
            else:
                print(f"  {t:7.2f}s  {side} arm  event: {event.name}", flush=True)
            return
        sample = p.parse_imu_sample(data)
        if sample is not None and self.imu:
            a, b, c = sample.words
            print(f"  {t:7.2f}s  word0 {a:8.2f}  word1 {b:8.2f}  word2 {c:8.2f}", flush=True)

    def on_disconnect(self, _client: Any) -> None:
        self.lost = True
        print(f"!! Connection lost on the {self.side} arm.", flush=True)


async def connect(arm: Arm, force_panel: bool) -> bool:
    from bleak import BleakClient

    try:
        arm.client = BleakClient(arm.device, timeout=20, disconnected_callback=arm.on_disconnect)
        await arm.client.connect()
    except Exception as e:
        print(f"!! Could not connect to the {arm.side} arm: {type(e).__name__} {e}")
        return False
    has_smp = any("8d53dc1d" in str(s.uuid) for s in arm.client.services)
    arm.link = CfwLink(arm.client, arm.side, arm.on_event)
    try:
        paired = await arm.link.prepare()  # pair (no-op when bonded), learn the MTU, notifications on
    except Exception as e:
        print(f"!! {arm.side}: pairing failed: {type(e).__name__} {e}. See docs/glasses-glassly.md, Pairing.")
        return False
    print(f"  {arm.side}: connected, paired in {paired:.2f} s, packet size {arm.link.packet_size} bytes"
          f"{', update service present (never written)' if has_smp else ''}")  # fmt: skip
    try:
        identity = await arm.link.ping()
    except Asleep:
        print(ASLEEP.format(side=arm.side))
        return False
    print(f"  {arm.side}: {identity}")
    reply = await arm.link.request(p.info())
    print(f"  {arm.side}: INFO {p.parse_info(reply.body) if reply.ok else p.status_name(reply.status)}")
    if identity.revision < p.REV_SHAPES:
        print(f"  {arm.side}: revision below {p.REV_SHAPES}: outlines are drawn as square bars")
    flags = p.IN_REPORT_GESTURES | p.IN_KEEP_GESTURES | p.IN_REPORT_EVENTS
    if force_panel:
        flags |= p.IN_HOST_PANEL
    if identity.revision >= p.REV_GESTURES:
        reply = await arm.link.request(p.input_control(flags))
        print(f"  {arm.side}: tap reports on ({p.status_name(reply.status)})")
    if force_panel:
        reply = await arm.link.request(p.panel(p.PANEL_FORCE_ON))
        print(f"  {arm.side}: panel forced on ({p.status_name(reply.status)}, {p.parse_panel(reply.body)})")
    return True


async def draw_arm(arm: Arm, scene: list[dict], mode: str) -> tuple[int | None, int, int]:
    """(status or None on timeout, bytes, packets) for one arm; partial when `mode` allows."""
    assert arm.link is not None
    message = p.compile_update(arm.last_scene, scene, arm.link.revision, mode)
    if not message:
        return p.OK, 0, 0
    packets = len(p.stream_packets(message, 0, arm.link.packet_size))
    arm.last_scene = None
    try:
        status = await arm.link.send_message(message)
    except TimeoutError:
        return None, len(message), packets
    if status in (p.OK, p.PANEL_OFF):
        arm.last_scene = list(scene)
    return status, len(message), packets


async def draw(
    arms: list[Arm], scene: list[dict], label: str, mode: str = "full", quiet: bool = False
) -> float:
    """Both arms at the same time; returns the seconds until both acknowledged."""
    live = [a for a in arms if a.link is not None and not a.lost]
    started = time.monotonic()
    results = await asyncio.gather(*(draw_arm(a, scene, mode) for a in live))
    took = time.monotonic() - started
    if not quiet:
        for arm, (status, size, packets) in zip(live, results, strict=True):
            if status is None:
                print(f"  {arm.side}: {label}: no acknowledgement")
                continue
            note = " (not worn? the frame waits until the panel comes on)" if status == p.PANEL_OFF else ""
            print(f"  {arm.side}: {label}: {p.status_name(status)}{note}, {size} bytes in {packets} packets")
        print(f"  both arms: {took * 1000:.0f} ms")
    return took


def bench_scenes(i: int) -> tuple[list[dict], list[dict]]:
    """A new screen (question i with two answers) and the same screen with the focus moved."""
    state = new_state()
    questions = ["Would you like tea or coffee?", "Shall we go now or later?", "Is it warm or cold outside?"]
    answers = [["tea", "coffee"], ["now", "later"], ["warm", "cold"]]
    state.heard = Heard(questions[i % 3], 0.0)
    if i % 2:
        state.suggestions = [Suggestion(s.lower().split(), s, "model") for s in
                             ("I would like a cup of tea.", "I want a coffee.", "In a while.")]  # fmt: skip
        state.focus = Focus("suggestions", 0)
        first = render_scene(state)
        state.focus = Focus("suggestions", 1)
        return first, render_scene(state)
    state.buttons = Buttons("choice", answers[i % 3])
    state.focus = Focus("buttons", 0)
    first = render_scene(state)
    state.focus = Focus("buttons", 1)
    return first, render_scene(state)


async def bench(arms: list[Arm], n: int, mode: str) -> None:
    new_times: list[float] = []
    move_times: list[float] = []
    for i in range(n):
        first, moved = bench_scenes(i)
        new_times.append(await draw(arms, first, "new", mode, quiet=True))
        move_times.append(await draw(arms, moved, "move", mode, quiet=True))
    for name, times in (("new screen", new_times), ("focus move", move_times)):
        ms = [t * 1000 for t in times]
        print(
            f"  {mode:>5} {name}: median {statistics.median(ms):.0f} ms, slowest {max(ms):.0f} ms, "
            f"fastest {min(ms):.0f} ms over {len(ms)}"
        )


def screen_one() -> list[dict]:
    lines = [
        "Line one: what was heard goes here",
        "Line two: the answer options",
        "Line three: the bottom row",
    ]
    scene: list[dict] = [
        {"t": "rect", "x": 0, "y": 0, "w": 640, "h": 200, "r": 12, "stroke": 2},
        {"t": "text", "x": 20, "y": 8, "w": 600, "h": 27, "text": APP_NAME, "lines": 1},
    ]
    for i, line in enumerate(lines):
        scene.append({"t": "text", "x": 20, "y": 62 + 40 * i, "w": 600, "h": 27, "text": line, "lines": 1})
    return scene


async def restore(arms: list[Arm]) -> None:
    for arm in arms:
        link = arm.link
        if link is None or arm.lost or link.identity is None:
            continue
        for packet in (
            p.input_control(0) if (link.revision or 0) >= p.REV_GESTURES else None,
            p.imu_control(50, 0) if arm.imu else None,
            p.fill(0, 0, p.CANVAS_W, p.CANVAS_H, 0, push=True),
        ):
            if packet is None:
                continue
            try:
                await link.request(packet, 2.0)
            except Exception as e:
                print(f"  {arm.side}: restore step failed: {type(e).__name__}")
        print(f"  {arm.side}: taps back to the stock handler, lens blanked")
    for arm in arms:
        if arm.client is not None:
            try:
                await arm.client.disconnect()
            except Exception:  # noqa: S110 - leaving anyway
                pass


async def main(args: argparse.Namespace) -> int:
    step(f"Scanning for {args.scan_seconds:g} s")
    seen = await scan(args.scan_seconds)
    if not seen:
        print(NOT_FOUND)
        return 1
    for address, (_device, name, rssi) in sorted(seen.items(), key=lambda kv: -kv[1][2]):
        channel, side = parse_name(name) or ("?", "?")
        print(f"  channel {channel:>3}  {side}  {rssi:>4} dBm  {address}  {name}")
    if args.scan_only:
        return 0
    pair = choose_pair(seen, args.channel)
    where = f" on channel {args.channel}" if args.channel else ""
    if pair is None:
        candidates = [(d, n, r) for d, n, r in seen.values()
                      if not args.channel or (parse_name(n) or ("",))[0] == args.channel]  # fmt: skip
        if not candidates:
            print(f"No arm{where}.")
            return 1
        device, name, _rssi = max(candidates, key=lambda c: c[2])
        side = (parse_name(name) or ("", "?"))[1]
        print(ONE_ARM.format(side=side, where=where))
        arms = [Arm(side, device)]
    else:
        print(f"  using the pair on channel {pair['channel']}")
        arms = [Arm("L", pair["L"]), Arm("R", pair["R"])]

    try:
        step("Connecting, pairing, PING, INFO")
        ok = await asyncio.gather(*(connect(a, args.force_panel) for a in arms))
        arms = [a for a, good in zip(arms, ok, strict=True) if good or a.link is not None]
        live = [a for a, good in zip(arms, ok, strict=True) if good]
        if not live:
            return 2

        if args.bench:
            for mode in args.modes.split(","):
                step(f"Bench, mode {mode}: {args.bench} new screens and {args.bench} focus moves")
                for a in live:
                    a.last_scene = None
                await bench(live, args.bench, mode)
        elif args.scene_json:
            step(f"Drawing {args.scene_json}")
            scene = json.loads(Path(args.scene_json).read_text())
            if not isinstance(scene, list):
                print("The file must hold a JSON list of draw items.")
                return 1
            await draw(live, scene, "scene")
            await asyncio.sleep(args.hold)
        else:
            step("Test screen 1: a frame round the canvas, the app name and three lines")
            await draw(live, screen_one(), "screen 1")
            await asyncio.sleep(args.hold)

            step("Test screen 2: a question with two answer boxes, the focus moves every second")
            state = new_state()
            state.heard = Heard("Would you like tea or coffee?", 0.0)
            state.buttons = Buttons("choice", ["tea", "coffee"])
            for i in range(6):
                state.focus = Focus("buttons", i % 2)
                await draw(live, render_scene(state), f"focus on box {i % 2 + 1}")
                await asyncio.sleep(1.0)

        if args.imu:
            right = next((a for a in live if a.side == "R"), None)
            if right is None or right.link is None or (right.link.revision or 0) < p.REV_IMU_STREAM:
                print("Head motion comes from the right arm only (revision 23 or later); skipping.")
            else:
                step(f"Attitude words for {args.imu:g} s: tilt the head left and right, then nod")
                right.imu = True
                for a in live:
                    a.started = time.monotonic()
                reply = await right.link.request(p.imu_control(50, 0xFFFF))
                print(f"  R: streaming ({p.status_name(reply.status)})")
                await asyncio.sleep(args.imu)
                await right.link.request(p.imu_control(50, 0))
                right.imu = False

        if args.seconds > 0 and not args.bench:
            table = "; ".join(f"{what} = {nav}" for what, nav, _ in GESTURE_TABLE)
            step(f"Taps for {args.seconds:g} s: {table}")
            for a in live:
                a.started = time.monotonic()
            await asyncio.sleep(args.seconds)
        if any(a.lost for a in live):
            print("The connection was lost during the check: the hall is busy; move closer and run it again.")
        return 0
    finally:
        step("Restoring")
        await restore(arms)


def arguments(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--channel", default="", help="the pair to use: the number in G1_<channel>_L_...")
    ap.add_argument("--scan-seconds", type=float, default=8.0)
    ap.add_argument("--scan-only", action="store_true")
    ap.add_argument("--seconds", type=float, default=20.0, help="how long to print taps (0 = skip)")
    ap.add_argument("--imu", type=float, default=0.0, help="print the attitude words for N seconds")
    ap.add_argument("--force-panel", action="store_true", help="switch the panel on although not worn")
    ap.add_argument("--scene-json", default="", help="draw this JSON draw list instead of the tests")
    ap.add_argument("--hold", type=float, default=4.0, help="seconds to keep each still screen up")
    ap.add_argument("--bench", type=int, default=0, help="time N new screens and N focus moves, then stop")
    ap.add_argument(
        "--modes", default="boxes", help="redraw modes to bench, comma-separated: boxes,union,full"
    )
    return ap.parse_args(argv)


if __name__ == "__main__":
    try:
        sys.exit(asyncio.run(main(arguments())))
    except KeyboardInterrupt:
        print("\nStopped.")
        sys.exit(130)
