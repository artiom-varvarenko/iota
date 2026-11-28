"""Step-by-step check of the Even Realities G1 glasses. Run it with the glasses on:

    uv run python tools/glasses_check.py              # scan, connect, 3 test screens, 30 s of touch events
    uv run python tools/glasses_check.py --scan-only  # only list what Bluetooth sees

Before you start: glasses charged and out of the case, and the phone's Bluetooth off (or the Even app
closed), because each arm accepts only one connection. See docs/hardware.md.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from oneletter.glasses import g1  # noqa: E402
from oneletter.glasses.layout import render  # noqa: E402
from oneletter.state import Buttons, Focus, Heard, new_state  # noqa: E402

NOT_FOUND_HELP = """\
No G1 arms were found. Check, in this order:
  1. The glasses are out of the case and awake (put them on, or tap a touch bar).
  2. They are charged (put them in the case on the cable for a minute, then take them out again).
  3. They are not connected to the phone: turn the phone's Bluetooth off or force-close the Even app.
     A connected arm stops advertising, so this laptop cannot see it.
  4. This laptop's Bluetooth is on: `bluetoothctl show` must say "Powered: yes".
"""

HALF_FOUND_HELP = """\
Only one arm was found. Each arm is its own Bluetooth device and both are needed.
The missing arm may still be connected to the phone, or asleep: turn the phone's Bluetooth off and
tap the touch bar on that side, then run this again."""


def test_screens() -> list[tuple[str, list[str]]]:
    """Three screens: plain lines, full width, and a real layout from the app."""
    st = new_state()
    st.heard = Heard("Would you like tea or coffee?", 0.0)
    st.buttons = Buttons("choice", ["tea", "coffee"])
    st.focus = Focus("buttons", 0)
    return [
        ("1 of 3: five numbered lines", [f"One Letter test, line {i}" for i in range(1, 6)]),
        (
            "2 of 3: full width (38 characters)",
            ["<" + "-" * 36 + ">", "0123456789" * 3 + "01234567", "", "", "end"],
        ),
        ("3 of 3: the app's own layout", render(st)),
    ]


async def step_scan(seconds: float) -> tuple[g1.Found, g1.Found] | None:
    print(f"Step 1: scanning Bluetooth for {seconds:.0f} seconds ...")
    try:
        found = await g1.scan(seconds, stop_on_pair=False)
    except Exception as exc:  # no adapter, BlueZ not running, permission
        print(f"  Bluetooth scan failed: {exc}")
        print("  Is Bluetooth on? Try `bluetoothctl power on`.")
        return None
    arms = [f for f in found if g1.parse_name(f.name)]
    named = [f for f in found if f.name and not g1.parse_name(f.name)]
    print(f"  {len(found)} devices seen, {len(named)} with a name, {len(arms)} G1 arms.")
    for f in arms:
        print(f"  G1 arm: {f.name}  {f.address}  RSSI {f.rssi}")
    pair = g1.pick_pair(arms)
    if pair:
        print(f"  Pair found: left {pair[0].name}, right {pair[1].name}.")
        return pair
    print(HALF_FOUND_HELP if arms else NOT_FOUND_HELP)
    if named:
        print("  Other named devices nearby: " + ", ".join(sorted({f.name for f in named})[:15]))
    return None


async def run(args: argparse.Namespace) -> int:
    pair = await step_scan(args.scan_seconds)
    if args.scan_only:
        return 0 if pair else 1
    if pair is None:
        return 1

    channel = g1.parse_name(pair[0].name)[0]
    glasses = g1.G1Glasses(channel=channel, scan_seconds=args.scan_seconds)
    events: list[tuple[float, str, bytes]] = []
    glasses.on_raw(lambda side, data: events.append((time.monotonic(), side, data)))
    taps: list[str] = []
    glasses.on_tap(taps.append)

    print("Step 2: connecting to both arms (left first) ...")
    await glasses.start()
    try:
        if not await glasses.wait_connected(args.scan_seconds + 2 * g1.CONNECT_TIMEOUT):
            print(f"  Could not connect: {glasses.status}")
            print("  If the arms were found but will not connect, they may need to be paired once:")
            print("  `bluetoothctl`, then `pair <address>` for each arm, then run this again.")
            return 1
        print("  Connected to both arms.")

        print("Step 3: three test screens, 4 seconds each. Look at the display.")
        for title, lines in test_screens():
            await glasses.show(lines)
            ok = await glasses.wait_sent(lines, 6.0)
            print(f"  Screen {title}: {'both arms acknowledged' if ok else 'NOT acknowledged'}")
            for line in lines:
                print(f"    |{line}")
            await asyncio.sleep(4.0)

        await glasses.show(["Touch test: tap, double tap,", "long press. Watch the laptop."])
        print(f"Step 4: printing every touch event for {args.touch_seconds:.0f} seconds.")
        print("  Try: single tap left, single tap right, double tap, long press left.")
        start = time.monotonic()
        shown = 0
        while time.monotonic() - start < args.touch_seconds:
            await asyncio.sleep(0.1)
            while shown < len(events):
                at, side, data = events[shown]
                shown += 1
                if data[:1] == bytes([g1.CMD_TEXT]) or data[:1] == bytes([g1.CMD_HEARTBEAT]):
                    continue  # replies to our own packets
                direction = g1.touch_dir(side, data)
                label = f"-> nav {direction}" if direction else "(not mapped)"
                print(f"  {at - start:5.1f} s  {side} arm  {data.hex(' ')}  {label}")
            if not glasses.connected:
                print(f"  The connection dropped: {glasses.status}")
        print(f"  {len(taps)} touch events mapped to nav: {', '.join(taps) or 'none'}")
        print("Done. To change which gesture does what, edit TOUCH_MAP in oneletter/glasses/g1.py.")
        return 0
    finally:
        await glasses.show(["One Letter check finished."])
        await asyncio.sleep(1.0)
        await glasses.stop()


def main() -> int:
    p = argparse.ArgumentParser(description="Check the Even Realities G1 glasses step by step.")
    p.add_argument("--scan-only", action="store_true", help="only scan and list what is seen")
    p.add_argument("--scan-seconds", type=float, default=10.0)
    p.add_argument("--touch-seconds", type=float, default=30.0)
    try:
        return asyncio.run(run(p.parse_args()))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
