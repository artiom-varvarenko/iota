# Hardware

> These notes are for the **stock** G1 firmware (`g1.py`). For glasses on Glassly's custom firmware
> (driver `g1cfw`: pairing, gestures, measured speed) see [glasses-glassly.md](glasses-glassly.md).

## Even Realities G1 glasses

The glasses show what the other person said and the reply options, in the wearer's view. The touch bars on
the arms can pick an option. The laptop talks to them directly over Bluetooth Low Energy; no phone and no
internet are involved.

Set `driver = "g1"` in the `[glasses]` section of your config to use them. With the default `driver = "sim"`
the app keeps the screen in memory only, and the stage page mirrors it.

### Prepare the glasses

1. Charge them. Put them in the case on the cable for a few minutes if unsure.
2. Take them out of the case and put them on (or tap a touch bar), so they are awake.
3. Turn the phone's Bluetooth off, or force-close the Even Realities app. Each arm accepts only one
   connection at a time, and an arm that is connected to the phone stops advertising, so the laptop cannot
   see it.
4. Check the laptop's Bluetooth: `bluetoothctl show` must say `Powered: yes`.

### Run the check

```
uv run python tools/glasses_check.py              # the full check, about a minute
uv run python tools/glasses_check.py --scan-only  # only list what Bluetooth sees
```

It goes step by step:

1. **Scan** for 10 seconds and print every G1 arm it sees, with its address and signal strength (RSSI). Each
   arm is its own Bluetooth device named like `Even G1_12_L_ABCDEF` (left) and `Even G1_12_R_123456`
   (right); the number after `G1_` pairs the two arms. If no arm is found it says so and lists what to check
   (asleep, in the case, still connected to the phone, Bluetooth off). If only one arm is found it says
   that the other one is probably still connected to the phone or asleep.
2. **Connect** to both arms, left first.
3. **Three test screens**, four seconds each: five numbered lines, a full-width line of 38 characters, and the
   app's own layout for "Would you like tea or coffee?". For each it prints whether both arms acknowledged
   it, and the lines that should be on the display.
4. **Touch events** for 30 seconds: every event from either arm, as raw bytes, with the nav direction it maps
   to. Try a single tap on each side, a double tap and a long press on the left.

### What the display shows

`oneletter/glasses/layout.py` turns the app state into at most 5 lines of at most 38 ASCII characters:

```
< Would you like tea or coffee?
[Tea]  Coffee
> I would like a cup of tea please.
  I want a cup of tea please.
>> Tea.
```

- `< ` what was heard; `[...]` the focused answer button; `> ` the focused suggestion; `>> ` what is being said.
- While a word is being corrected: the sentence with that word in `[brackets]`, then the other words, the
  focused one marked `>`.
- The quick replies (Yes, No, Thanks, One moment, Not that, Say again) appear only while the focus is on them.
- Letters typed while suggestions are still being computed are shown as `  i w l ...`.

### Touch bar gestures

| Gesture | Arm | Nav action |
|---|---|---|
| Single tap | left | `left` (previous item) |
| Single tap | right | `right` (next item) |
| Double tap | either | `ok` (say the focused item) |
| Long press | left | `back` |

The table is `TOUCH_MAP` at the top of `oneletter/glasses/g1.py`; change it there. Triple tap is left alone
because the glasses use it to toggle silent mode. The main selector in the demo is the Flipper Zero
(see `remote.md`); the touch bar is a second way.

### How the driver works

`oneletter/glasses/g1.py` is a small driver of our own on `bleak`:

- It scans for the two arms by their advertised names, connects to both, and subscribes to notifications on
  the Nordic UART service each arm exposes.
- A heartbeat (`0x25`) goes to both arms every 8 seconds; three missed answers in a row count as a drop.
- A screen is sent as text command `0x4E`, split into packets of at most 191 bytes of text, each with the
  sequence number, packet count and index, and the "new content, text show" status `0x71`. All packets go to
  the left arm first, each waiting for its acknowledgement (`0xC9`), and then to the right arm.
- All Bluetooth work runs in one background task. `show()` only stores the newest lines, so the hub never
  waits on the radio and screens that were overtaken are skipped.
- After a drop it scans and connects again, waiting 1, 2, 4 ... up to 30 seconds between tries.
- A touch event makes the driver send the current screen again, in case the glasses closed it.

Sources: the maker's protocol notes and demo app, [even-realities/EvenDemoApp](https://github.com/even-realities/EvenDemoApp)
(BSD 2-Clause licence), and the community Python package
[even-glasses](https://github.com/emingenc/even_glasses) (GPL-3.0). We read both for the protocol facts; no
code was copied, and neither is a dependency (the GPL would not fit this Apache-2.0 repo).

### Known limits

- Text only; no images and no use of the glasses' microphone.
- ASCII only. Other characters are folded (`é` to `e`, curly quotes to straight) or shown as `?`.
- The screen is not centred vertically; short screens sit at the top.
- Each screen is a fresh "text show" page; there is no paging and no scrolling.
- If BlueZ reports a small MTU the driver sends smaller packets; if it reports none it assumes the
  191-byte packets of the maker's demo (which asks for an MTU of 251).

### Not yet tested on the real glasses

As of 29 Nov 2026 the driver has run only against fake arms in the test suite
(`tests/test_glasses_layout.py`). A 10-second scan with `--scan-only` did see both arms of a G1 pair
advertising, but nothing was sent to them. Still unverified on the device:

- that the arms connect from Linux without pairing first (if not: `bluetoothctl`, then `pair <address>`
  for each arm);
- that the `0x71` text screens appear as laid out, and how many characters really fit on a line;
- which touch events the glasses send while a text screen is showing, and whether a double tap closes it;
- how long it takes to send one screen, and how the connection behaves over a whole demo.

## Before a demo

### The preflight check

Run this before every run of the app in front of people, and again just before a live demo:

```bash
uv run python tools/preflight.py                 # one line per item: OK, WARN or FAIL, and a fix after "->"
uv run python tools/preflight.py --take final --json preflight-final.json   # name the run, keep the result
```

It changes nothing, plays no sound and never prints the pairing code. It exits 1 when any item is FAIL,
and every FAIL line ends with a fix.
Each check has its own time limit, and the whole run ends within ten seconds. It reads the settings of the
hub that is running (its command line and config file), or `--config` when no hub runs.

| Item | What it looks at |
|---|---|
| sentence model, buttons model | one GET of llama.cpp's `/lora-adapters` each: the server answers, and which adapter is loaded at which scale (no adapter, or scale 0, is FAIL: that is the untouched model; two adapters on at once is WARN) |
| recogniser | one GET of the whisper.cpp server's `/health` (no audio is sent) |
| voice | the configured voice writes a short WAV into a temporary folder; nothing is played |
| hub | `/api/health`, then the state over `/ws` the way a page gets it, without sending an action: which models, voice and glasses driver the hub has |
| phone link | the phone address the hub printed, fetched from the laptop's own network address with the kept pairing code (and refused without it); FAIL when the laptop's address changed since the hub started, because the QR code then points at the old one |
| glasses | connected, searching or absent, from the hub's state: no Bluetooth, no waiting |
| phrase store | where the user's sentences are kept and how many it holds; WARN when it is not empty, because those sentences rank first (`--store :memory:` starts empty) |
| firewall | whether the hub's port is open to the local network, from ufw's rule files (readable without root); otherwise "cannot tell" |
| internet | the routing table, then one TCP connection attempt to 1.1.1.1:443 with a one-second limit; WARN when it answers (the app needs no internet, so this is never FAIL) |
| battery | level, charger, and the minutes left at the present draw |
| clock | the time against `--deadline` (default 13:30) |

`--skip voice,internet` leaves items out.

### The phone on a hotspot

The phone and the laptop must be on the same network. A hall's Wi-Fi often keeps devices apart, so use the
phone's own hotspot:

1. On the phone, switch the hotspot on. Switch mobile data off if the demo shows that nothing uses the
   internet (the preflight's internet line then says "absent" or "did not answer").
2. Connect the laptop to the hotspot's Wi-Fi, before starting the hub.
3. Start the hub with `--lan`. It prints the phone address for the network it finds at start, and the QR
   code on the stage page holds that address. If the hub was already running on another network, restart it:
   the pairing code is kept, but the phone still has to scan the QR code once, because the address is new.
4. Scan the QR code on the stage page with the phone. Run the preflight: the phone link line must be OK.

### The USB fallback

If no network works, connect the phone with a USB cable (USB debugging switched on in the phone's developer
options) and run on the laptop:

```bash
adb reverse tcp:8765 tcp:8765
```

The phone then opens `http://127.0.0.1:8765/`. That address reaches the hub through the cable, and the
hub sees a client on the laptop itself, so no pairing code and no `--lan` are needed, and the laptop's
Wi-Fi can stay off (Bluetooth for the glasses and the remote stays on). The QR code is not used in this
case. `adb reverse --remove-all` undoes it. This fallback has not yet been tried with the phone.
