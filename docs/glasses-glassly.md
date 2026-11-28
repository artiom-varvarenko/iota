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
3. No pairing is needed: this firmware accepts any central.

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
```

What each step should show:

| Step | Expected |
|---|---|
| Scan | every G1 arm in range, with channel, side and signal strength; then "using the pair on channel N". "No G1 arm was found" or "Only the L arm..." explain what to check. |
| Connect | per arm: the packet size, `G1CFW/<n> on 1.6.3` (the firmware revision), INFO (panel power, canvas size), VIEW (where the canvas sits on the panel), "tap reports on (ok)". A sleeping pair gives the "take them out of the case" message. |
| Test screen 1 | in both lenses: a rounded frame round the whole canvas, "One Letter" at the top and three lines of text. Status `ok`; `panel off` means the glasses think they are not worn (use `--force-panel` on a table). |
| Test screen 2 | "Would you like tea or coffee?" at the top and two boxes, "Tea" and "Coffee"; the thick outline moves between them once a second for six seconds. |
| Attitude (`--imu N`) | three numbers per line from the right arm, 20 a second. Tilt your head left and right, then nod, and note which column moves and in which direction: that sets the head-gesture axes. |
| Taps (`--seconds N`, default 20) | one line per tap with the arm, the gesture and the nav direction it maps to. |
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

The table is `GESTURES` at the top of `oneletter/glasses/g1cfw.py`. While the app runs, taps are kept from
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

`scene.render_scene(state)` builds this as a draw list; `cfwproto.compile_scene` turns it into one
message that clears the frame, draws everything and pushes the whole frame once. Both arms get the same
scene, at most four a second, and only when it changed.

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

## Not yet tried on the real glasses

All of this was written and unit-tested without hardware (`tests/test_cfwproto.py`, `test_scene.py`,
`test_head.py`). Not yet seen on a real pair: the drawing itself, the text width estimate (11 px per
character), the exact meaning of the text box's right and bottom edges, the INFO and VIEW reply layouts,
packet sizes above 23 bytes on BlueZ, the tap mapping, `force_panel`, and the head-gesture thresholds and axes.

## How it differs from the stock-firmware driver (`g1.py`)

| | Stock firmware (`g1.py`) | Glassly firmware (`g1cfw.py`) |
|---|---|---|
| Display | five lines of plain text (`show(lines)`) | a 640 x 200 canvas with text and shapes (`show_scene(scene)`); `show` does nothing |
| Order | left arm first, then right | both arms the same scene, independently |
| Taps | stock touch-bar events; some also trigger stock features | every tap on both arms as an event, kept from the stock handler |
| Pairing | the stock firmware drops a central that is not the bonded phone | any central can connect and stay connected |
| Extras | heartbeat every 8 s | revision check by PING, wear status, optional head gestures |
