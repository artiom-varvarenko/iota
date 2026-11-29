# The G1 glasses on Glassly's custom firmware

One Letter can draw on Even Realities G1 glasses that run **G1CFW**, the custom firmware of the Glassly G1
project ([tetramo-labs/glassly-g1-cfw](https://github.com/tetramo-labs/glassly-g1-cfw)). The firmware keeps
the stock G1 application and adds a private command set (command byte `0xF0`) over the same Bluetooth
serial service: text anywhere on a 640 x 200 canvas, rounded boxes and other shapes, every temple tap as
an event, and the head attitude from the motion sensor. With it installed, the stock screens no longer
draw, so the stock-firmware driver (`g1.py`) shows nothing; use this one.

Our code (`oneletter/glasses/cfwproto.py`, `scene.py`, `g1cfw.py`, `head.py` and
`tools/glasses_cfw_check.py`) is our own implementation, written from the project's protocol notes. No code
was copied from it. All credit for the firmware and its documentation goes to the Glassly G1 project.

## Prepare the glasses

1. Charge them. Take them **out of the case**, or at least open the lid. In the closed case the glasses
   go into deep sleep: they still accept a Bluetooth connection, but every command goes unanswered and
   the link drops after a few seconds. The tools say so ("connected but no reply to PING").
2. **Close the Glassly phone app** (or switch the phone's Bluetooth off). The laptop drives both arms itself.
3. The laptop must be **paired (bonded)** with both arms; see "Pairing" below. The driver and the check
   tool pair by themselves right after connecting (a no-op when the bond already exists).

Each arm is its own Bluetooth device, advertised as `Even G1_<channel>_L_<id>` and
`Even G1_<channel>_R_<id>`. The two arms of one pair share the channel number. In a crowded room set
`channel` in the config to pick your pair.

## Run the check

```
uv run python tools/glasses_cfw_check.py                 # with the glasses on your head
uv run python tools/glasses_cfw_check.py --force-panel   # glasses lying on the table
uv run python tools/glasses_cfw_check.py --imu 20        # print the attitude words for 20 s
uv run python tools/glasses_cfw_check.py --scene-json scene.json   # draw a draw list from a file
uv run python tools/glasses_cfw_check.py --channel 7     # only the pair on channel 7
uv run python tools/glasses_cfw_check.py --channel 7 --bench 10 --modes outline,boxes,full   # speed
```

What each step should show:

| Step | Expected |
|---|---|
| Scan | every G1 arm in range, with channel, side and signal strength; then "using the pair on channel N". "No G1 arm was found" or "Only the L arm..." explain what to check. |
| Connect | per arm: the pairing time, the packet size (255 bytes), `G1CFW/<n> on 1.6.3` (the firmware revision), INFO (panel power, canvas size), "tap reports on (ok)". A sleeping pair gives the "take them out of the case" message. Both arms are connected and drawn at the same time. |
| Test screen 1 | in both lenses: a rounded frame round the whole canvas, "One Letter" at the top and three lines of text. Status `ok`; `panel off` means the glasses think they are not worn (use `--force-panel` on a table). |
| Test screen 2 | "Would you like tea or coffee?" at the top and two boxes, "Tea" and "Coffee"; the thick outline moves between them once a second for six seconds. |
| Attitude (`--imu N`) | three numbers per line from the right arm, 20 a second. Tilt your head left and right, then nod, and note which column moves and in which direction: that sets the head-gesture axes. |
| Taps (`--seconds N`, default 20) | one line per tap with the arm, the gesture and the nav direction it maps to (the table below). |
| Bench (`--bench N`) | N new screens and N focus moves per mode in `--modes`; prints the median, slowest and fastest time from handing a scene over until both arms acknowledged it. No tap step. |
| Restoring | on exit, also on Ctrl-C: the taps go back to the stock handler and both lenses are blanked. |

"Connection lost" during a step means the radio dropped the link (common in a busy hall); run it again
closer to the laptop.

## Gestures

| Gesture | Nav direction |
|---|---|
| Right arm, single tap | `ok` (say / pick the focused item) |
| Left arm, single tap | `right` (next option) |
| Double tap, either arm | `back` |
| Triple tap, either arm | `down` (next row) |

The table is `GESTURES` (and `GESTURE_TABLE`, which the check tool prints) at the top of
`oneletter/glasses/g1cfw.py`. While the app runs, taps are kept from
the stock handler, so they do not open the dashboard or the microphone.

Optional head gestures (config `head = true`): a quick tilt left or right gives `left` / `right`, a quick
nod gives `ok`. A slow drift, walking, or holding a new pose does nothing. Which attitude word is the tilt
and which the nod, and their signs, are parameters (`head.py`); find them with `--imu`.

## What the wearer sees

The canvas is 640 x 200 with text rows 27 px apart:

```
+--------------------------------------------------------------+
|| Would you like tea or coffee?                               |  what was heard, two lines at most
|                                                              |
| /=========\  +--------+                                      |  answer boxes; thick outline = focus
| [  Tea    ]  | Coffee |                                      |
| \=========/  +--------+                                      |
|                                                              |
|| >> Tea.                                                     |  the sentence being spoken
+--------------------------------------------------------------+
```

Instead of the answer boxes the middle shows, depending on the state: up to three suggested sentences,
one per row, with an outline round the focused one; while a word is being corrected, the sentence with that
word in `[brackets]` and the other words as boxes; the typed letters while suggestions are being computed;
the quick replies when the focus is on them. With nothing to show there is only a small square in the
lower right corner, so the wearer knows the app is running.

`scene.render_scene(state)` builds this as a draw list. Each arm remembers the scene its frame holds and
`cfwproto.compile_update(old, new)` sends only the difference:

- **outline** (the driver's default, `DRAW_MODE` in `g1cfw.py`): when only outlines changed (the focus
  moved), each old outline is drawn again in black, the new one is drawn and only their boxes are flushed.
  Nothing is cleared, so the text inside is not redrawn. This holds when the outlines stay at the same
  places (answer boxes: thick and thin swap) and, since 29 Nov, also when an outline moves to another place
  (the next suggestion row), as long as nothing else crosses the old or the new outline except text lying
  wholly inside it.
- otherwise **boxes**: every changed item's box, grown until no unchanged item crosses its edge, is cleared,
  everything in it is redrawn in order and only that box is flushed;
- a first scene, a new connection, or a change over 60% of the canvas: the whole frame (clear, draw all,
  one flush).

There is no rate limit: each arm sends the newest scene as soon as the previous one was acknowledged, and
scenes handed over in between are skipped. `G1Cfw.last_ms` holds the seconds from the last scene being
handed over until every connected arm acknowledged it.

## Speed (measured 29 Nov, 00:55 to 01:05, glasses lying in the open case, panel off)

`uv run python tools/glasses_cfw_check.py --channel <n> --bench 10 --modes full,union,boxes`, then
`--modes outline,boxes,full`; both arms at the same time, 10 new screens and 10 focus moves per mode
(two answer boxes or three suggestions under a heard line):

| Mode | New screen, median / slowest | Focus move, median / slowest |
|---|---|---|
| full (before: what the driver sent for every change) | 429 / 520 ms; second run 480 / 561 ms | 440 / 519 ms; second run 480 / 601 ms |
| union (one box round all changes) | 480 / 561 ms | 361 / 401 ms |
| boxes | 400 / 480 ms; second run 359 / 519 ms | 300 / 439 ms; second run 300 / 402 ms |
| **outline** (default) | 202 / 243 ms | **149 / 152 ms** |

Targets: under 0.15 s for a focus move (met, just: 149 ms median), under 0.3 s for a new screen (the
outline run's new screens, which use the boxes path, measured 202 ms median, but the boxes and full runs
measured 359 to 480 ms, so the new-screen target is not reliably met).

What limits it, from a separate probe on the same pair (10 runs each, one arm at a time unless said):

| Measured | Median |
|---|---|
| PING round trip | 45 ms (left), 31 ms (right) |
| a message with only a tiny flush | 38 ms / 44 ms |
| the full test scene (167 bytes, one packet) | 196 ms / 188 ms |
| the same without its flush | 195 ms / 158 ms |
| one fill, whole canvas / 200 x 50 | 146 ms / 146 ms |
| the scene's text records alone (80 bytes) | 140 ms |
| the scene's outlines alone | 75 ms |
| both arms at once, the full scene | left 180 ms, right 441 ms |
| both arms at once, a tiny flush | left 29 ms, right 100 ms |

So the firmware's drawing (fills and text), not the bytes, sets the time of one arm, and the laptop does not
serve the two links in parallel: with both arms written at the same moment the second one finishes about
0.25 s after the first. Packet size is 255 bytes now (one packet for every test scene), so splitting is no
longer a cost. Not measured: the same with the glasses worn (panel on), and other Bluetooth adapters.

### What the app's own screen changes send (29 Nov, computed, not timed on the glasses)

The bench above times two invented screens. The app's real transitions, laid out by `scene.py` and
compiled by `compile_update` in the default mode for revision 56 (a script that builds each state and
prints the path and the records; no glasses involved):

| Transition | Path | Bytes | Records |
|---|---|---|---|
| question arrives (heard text only) | boxes x3 | 128 | 4 fill, 1 text, 3 flush |
| answer boxes appear | boxes x2 | 135 | 2 fill, 2 shapes, 2 text, 2 flush |
| focus moves between answer boxes | outline | 122 | 4 shapes, 2 flush |
| choice made (spoken line appears) | boxes x2 | 85 to 96 | 3 fill, 1 text, 2 flush |
| speech ends (screen back to empty) | boxes x4 | 96 | 4 fill, 4 flush |
| a letter typed | boxes x1 | 43 to 47 | 1 fill, 1 text, 1 flush |
| three suggestions appear | boxes x3 | 199 | 3 fill, 1 shapes, 3 text, 3 flush |
| focus moves to the next suggestion, before 29 Nov | boxes x1 | 112 | 1 fill, 1 shapes, 2 text, 1 flush |
| the same, now | outline | 61 | 2 shapes, 1 flush |

So before this change a focus move between suggestions cleared and redrew two rows of text, while a move
between answer boxes sent outlines only; the probe above measured text records at about 140 ms and outlines
at about 75 ms on one arm. The new path for the suggestion rows has **not been timed or looked at on the
lens yet**; if it leaves a trace, set `DRAW_MODE = "boxes"` in `g1cfw.py`.

Two things the hub's own `glasses_ms` (median 527 ms, slowest 941 ms in
`eval/results/hub_timing_4b-q6k-lora-vulkan_2026-11-29.md`, back-to-back steps, panel off) adds over the
bench, from reading the code: a scene handed over while the previous one is still being drawn waits until
that one is acknowledged (each arm sends only the newest scene, one at a time), and its time is counted from
the hand-over; and the hub's steps include the multi-fill transitions above, which the bench does not.

Where the two arms could be serialised, from reading the code (not measured): each arm has its own task and
its own `BleakClient`, so the driver never waits for the left arm before writing the right one. bleak 3.1 on
BlueZ sends every packet, with or without response, as a D-Bus `WriteValue` call; it calls `AcquireWrite`
only to learn the MTU and closes the descriptor at once. Every test scene fits one 255-byte packet, so a
message is one D-Bus call per arm. The 0.25 s lag of the second arm therefore lies below the driver (BlueZ,
the radio's connection events, or the glasses themselves); a timed test that writes the right arm first
would tell which.

### Measured 29 Nov, 07:55 to 08:10 (same pair, revision 56, lying in the open case)

Bench, `--bench 10 --modes outline,boxes`, INFO said **panel on** on both arms:

| Mode | New screen, median / slowest | Focus move, median / slowest |
|---|---|---|
| outline (default) | 548 / 633 ms | 300 / 439 ms |
| boxes | 520 / 600 ms | 400 / 560 ms |

So this morning both are about twice last night's panel-off run (202 / 243 and 149 / 152 ms). The hub's
own `glasses_ms` in a scripted conversation (`demo_drive.py --timing 3`, a hub with the real models, the
real glasses, a silent play command; the panel reported **off** during this run): 22 values, median 458 ms,
slowest 838 ms (this morning's file: 527 / 941 ms).

A scratch probe sent the same message to one arm alone, to both at once, and to both with the right arm
written first (10 each, medians, ms until the arm acknowledged):

| Message | L alone | R alone | both: L / R | both, R written first: R / L |
|---|---|---|---|---|
| tiny flush (11 bytes) | 93 | 49 | 42 / 50 | 49 / 35 |
| focus move, outline path (122 bytes) | 166 | 345 | 144 / 329 | 369 / 146 |
| full scene (167 bytes) | 210 | 470 | 213 / 450 | 450 / 214 |

The two arms **are** served in parallel: with both written at once each arm takes what it takes alone, and
writing the right arm first changes nothing. The "second arm finishes later" of last night is one arm being
slower to draw, not the laptop. Which arm is slow is not fixed: in a second probe a few minutes later (the
panel had gone off) the left arm took 370 ms for the full scene without its flush and the right 157 ms.
Each D-Bus write returned within 1 ms.

Writing through the socket BlueZ hands out with AcquireWrite instead of a D-Bus `WriteValue` (same probe,
run right after): full scene both arms 390 / 410 ms (median / slowest) against 450 / 530 ms, focus move
269 / 292 against 329 / 369 ms, tiny flush unchanged (53 against 53 ms). One run of ten each, after the
D-Bus run, with the arm-to-arm swing above being larger than this difference: not enough to change the
driver on.

Re-measured 08:11 to 08:13 (same pair, lying in the open case and charging), `--bench 10`: with INFO
**panel off**, outline 503 / 601 ms for a new screen and 320 / 400 ms for a focus move, boxes 479 / 520 and
380 / 441 ms; right after, with `--force-panel` (panel on), outline 300 / 536 and 180 / 391 ms. So the panel
being on does not explain the slower morning runs: the same mode swings by more than that from one run to
the next.

## Pairing

The firmware asks the host for security level 2 about five seconds after a connection and hangs up when
pairing does not complete; before that, no command is answered. So the driver calls bleak's `pair()` right
after connecting (Just Works, no PIN; measured 0.00 s when the bond already exists).

**A stale bond repairs itself.** It can happen that the laptop's record of one arm no longer matches the
arm's own: the link comes up and is dropped at the security step (BlueZ reports
`le-connection-abort-by-local`), so every connect of that arm fails while the other arm works. It came back
only after the laptop's record for that arm was removed and the arm was paired afresh. The driver now does
this itself: when a connect fails with that error text, or when a bonded arm fails to connect
`STALE_AFTER` (3) times in a row while the other arm is ready and a short scan still sees the arm (an arm
that is out of range, asleep or out of battery is not seen, and keeps its bond), it removes the record with
bleak's `unpair()`
(BlueZ `RemoveDevice`, no connection needed), scans for the arm again and pairs afresh, at most once per arm
every `REPAIR_EVERY` (300) seconds. It logs one line: `glasses L: pairing looked stale (...); removed the
laptop's record for this arm, pairing afresh`. Failures after the arm has answered (a dropped link, the
glasses asleep in the case) never count.

**Pairing the laptop removes the phone's bond**: the glasses keep one host. To give the glasses back to the
phone app afterwards: on the laptop `bluetoothctl devices Paired`, then `bluetoothctl remove <address>` for
both arms; on the phone remove the glasses in its Bluetooth settings, then add them again from the
glasses' own app, which pairs them anew. (Not tried tonight.)

## Packet size

The check tool used to print "packet size 20 bytes" and split a 203-byte scene into many packets. Cause: on
BlueZ, bleak's `max_write_without_response_size` of the write characteristic stays at the default 20 (it
never changed in 1.5 s after connecting, measured on both arms), because bleak learns the negotiated MTU
only through BlueZ's AcquireWrite. The driver now calls it (`acquire_packet_size` in `g1cfw.py`): MTU 498,
so 495 bytes per write, capped at the firmware's 255.

## How the driver behaves

- One background task per arm; `show_scene` only stores the newest scene, so the hub never waits on the radio.
- Reconnects with back-off (1 s doubling to 30 s) and rescans after repeated failures.
- PING first; the reported revision decides what is used. Revision 38 and later get rounded outlines;
  older builds get square outlines drawn as filled bars. Taps need revision 21, attitude streaming 23.
- When the glasses report "panel off" (not worn), the frame waits on the glasses and is sent again when
  they are put on or the next change arrives.
- `force_panel = true` switches the panel on through the mode that ignores the wear rule and leaves panel
  power to the host, for a pair lying on a table.
- On stop: taps back to the stock handler, lenses blanked, attitude streaming stopped, disconnect.

## Seen on the real glasses, and not yet

Seen (29 Nov, revision 56): full scenes with fills, text, rounded outlines and a moving thick focus outline
drew correctly and were readable; temple taps from both arms; INFO as parsed here; 255-byte packets
acknowledged. The VIEW query answers "bad length" on revision 56 and is no longer sent.

Not yet seen on the lens: the partial redraws ("outline" and "boxes"; the bench above ran with the panel off,
so the glasses acknowledged them but nobody looked), the text width estimate (11 px per character),
`force_panel`, and the head-gesture thresholds and axes.

## How it differs from the stock-firmware driver (`g1.py`)

| | Stock firmware (`g1.py`) | Glassly firmware (`g1cfw.py`) |
|---|---|---|
| Display | five lines of plain text (`show(lines)`) | a 640 x 200 canvas with text and shapes (`show_scene(scene)`); `show` does nothing |
| Order | left arm first, then right | both arms the same scene, at the same time |
| Taps | stock touch-bar events; some also trigger stock features | every tap on both arms as an event, kept from the stock handler |
| Pairing | the stock firmware drops a central that is not the bonded phone | the laptop must be bonded; the driver pairs after connecting |
| Extras | heartbeat every 8 s | revision check by PING, wear status, optional head gestures |
