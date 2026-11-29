# The remote: a Flipper Zero as a Bluetooth selector

One Letter can be driven with six keys: left, right, up, down, OK and back. When answer buttons are on
screen and nothing is typed, the five keys of the direction pad pick an answer in **one press**: the
answers are laid out like the pad, the most likely in the centre (section 1b). Everywhere else the keys
move the highlight between the answer buttons, the three suggestions, the word alternatives and the quick
row, and OK says the highlighted item. Any Bluetooth device that shows up as a keyboard and sends arrow keys works. We use a
Flipper Zero with its stock firmware, held at the side.

Status: written from the Flipper firmware source and the official docs. **Not yet tried with a real
Flipper.** Everything below marked "not checked" still needs a test on the device.

## 1. The Flipper side (stock firmware)

The Flipper app is called **Remote**. Its Bluetooth version is in the main menu under
**Apps > Bluetooth > Remote** (firmware source: `applications/system/hid_app`, app id `hid_ble`, name
"Remote", category "Bluetooth"; there is also a USB version under Apps > USB). On older firmware it was a
built-in "Bluetooth Remote" app; if it is missing from the menu, install "Remote" from the Flipper apps
catalog with the Flipper mobile app or qFlipper.

The app's menu, in the order of the current firmware source:

| Menu item | What it is |
|---|---|
| Keynote | presentation clicker: arrows, OK, back. **Use this one** |
| Keynote Vertical | the same keys with the screen turned 90 degrees, for holding the Flipper upright |
| Keyboard | an on-screen keyboard where you pick characters one by one (not useful here) |
| Media | volume and play/pause keys |
| Mouse, Mouse Clicker, Mouse Jiggler | mouse modes |
| TikTok Controller | Bluetooth only |
| Bluetooth Unpairing | Bluetooth only: forgets every paired phone or computer |

### Keys sent in Keynote and Keynote Vertical mode

Both modes run the same key handler (`views/hid_keynote.c`); only the drawing turns.

| Flipper button | HID key sent | Linux key name (evdev) | Browser `KeyboardEvent.key` | One Letter action |
|---|---|---|---|---|
| Up | Up Arrow | `KEY_UP` | `ArrowUp` | `pad up` |
| Down | Down Arrow | `KEY_DOWN` | `ArrowDown` | `pad down` |
| Left | Left Arrow | `KEY_LEFT` | `ArrowLeft` | `pad left` |
| Right | Right Arrow | `KEY_RIGHT` | `ArrowRight` | `pad right` |
| OK | Space | `KEY_SPACE` | `" "` | `pad ok` |
| Back, short press | Backspace, then the consumer key "AC Back" | `KEY_BACKSPACE`, then `KEY_BACK` | `Backspace`, then (Chrome) `BrowserBack` | `nav back` (once) |
| Back, long press | nothing (releases all keys) | | | |

The arrows and OK are held down while the button is held and released with it. Back is one quick press
and release of Backspace followed by one of AC Back. **One Back press therefore arrives as two keys.**
`oneletter/remote.py` counts them as one: a second back from a different key within 0.25 s is dropped.
The AC Back key is also the system Back key on Android and the browser Back key on Linux; see the
caveat in section 3.

How to leave Keynote mode on the Flipper: press and hold Back (not checked on a device).

## 1b. Five-way answers: one press per answer

When the other person asks something with likely answers, the answers are drawn like the five buttons of
the pad, on the glasses, the phone page and the stage page alike. The first, most likely answer is in the
centre (it has a second outline on the glasses and a thicker border on the pages), then left, right, up
and down. The pad key in that position says the answer at once; nothing else is spoken until a key or a
tap chooses (`state.pad_slots`, `state.five_way`).

| Options | Centre (OK) | Left | Right | Up | Down |
|---|---|---|---|---|---|
| 1 | 1st | | | | |
| 2 (for example Yes / No) | 1st | | 2nd | | |
| 3 | 1st | 2nd | 3rd | | |
| 4 | 1st | 2nd | 3rd | 4th | |
| 5 | 1st | 2nd | 3rd | 4th | 5th |
| more than 5 | a plain row; the keys move the highlight | | | | |

Two options take the centre and the right, not left and right of an empty centre: OK then always says
the most likely answer whatever the count, and "Yes  No" still reads in order. A key on an empty position
does nothing. OK says the highlighted answer: that is the centre one, unless temple taps moved the
highlight, so taps and the remote can be mixed (the arrows always say their own position).

Example, "How many spoons of sugar would you like?":

|  | Left | Centre | Right |
|---|---|---|---|
| Up |  | Three |  |
| Middle | None | **One** (OK) | Two |
| Down |  | Four |  |

The direct pick is the action `{"type": "pad", "dir": "ok" | "left" | "right" | "up" | "down"}`. It picks
only while the five-way answers are on screen: answer buttons with one to five options, nothing typed, no
word being corrected, and the highlight on the answers (not moved to the quick replies). Anywhere else
`pad` does exactly what `nav` does, so the keys keep their old meaning while typing. Safeguards:

- **Repeats and bounces.** Any `pad` press within 0.5 s of a direct pick is ignored (`state.PAD_GUARD`),
  so a key that bounces, or one press that arrives twice, never answers twice. A held key is one press:
  `remote.py` counts presses only (no auto-repeat), and the pages send a browser key repeat as `nav`,
  which can move the highlight but never answers.
- **Back** stays `nav back`. With answers on screen and nothing typed it steps the highlight off the
  answers onto the quick replies ("One moment", "Say again", "Not that"), which the pad keys could not
  reach otherwise; the keys then move along the quick row, and up returns to the answers.

Who sends what:

| Input | Sends | So |
|---|---|---|
| Remote paired to the phone or the laptop, keys reach a page (`shared.js bindKeys`) | arrows, OK: `pad`; Backspace, Escape: `nav back`; a held key's repeats: `nav` | one press per answer |
| Remote read by the hub (`remote.py`, evdev) | the same, through `Hub.pad` | one press per answer |
| Temple taps on the glasses | `nav` as before: left tap = next, right tap = say it, double = back, triple = down | the highlight walks the answers in their order (centre, left, right, up, down) and the right tap says the highlighted one |
| A tap on the phone or the stage page | `button` | as before |

Where the options come from: the tuned answer-buttons model (or, when it is not running, the built-in
rules) gives `yes_no`, `choice` or `open`. For an `open` question about an amount, a time or a feeling,
built-in rules in `oneletter/engine.py` (`scale_buttons`) add options of kind `scale`: how many (one, none,
two, three, four; "none" only where it fits), how much (some, a little, a lot, none), how long (an hour,
a few minutes, a couple of hours, all day), when / what time (in an hour, now, later, tomorrow; parts of
the day when a day is named), how often, how are you / how do you feel, how was it, how did you sleep,
pain, size and heat. These options are **rules, not the tuned model**: the pages label them "Likely answers
from built-in rules", and no score in this repository covers them. A scale is ordered so that the middle
row reads as the scale ("None One Two", "Now  In an hour  Later"). Questions such as "What is your
name?", "Where are you from?", "How much is it?" or "When did you arrive?" stay open (`tests/test_engine.py`).

## 1c. The answer tree (optional): 21 answers within two presses

Off by default; `[tree] enabled = true` in the config turns it on (`oneletter/tree.py`). Without it
everything in section 1b holds unchanged. With it, the five positions form a two-level tree:

- **Level one.** A question's own answers keep the positions of section 1b (one press says them). Every
  position left free holds a **category** instead: its label ends in ">" and the pages draw it dashed. One
  press opens it and says nothing.
- **Level two.** The five phrases of the open category, in the same layout (the first in the centre). One
  press says a phrase. Back (`nav back`: Backspace or Escape on a page, the remote's Back, a double temple
  tap) returns to level one; so does anything said, and anything newly heard. On the glasses the category's
  name sits in the free corner above left and "< back" below left; inside "Yes >" and "No >" the boxes leave
  out the leading "Yes, " / "No, " to fit (the voice says the whole phrase).
- **Phrase board.** When nothing specific can be answered (nothing heard, an open question, the last
  question already answered), level one is a phrase board: the centre holds the most likely thing to say,
  the four directions are categories. The centre is what the user said the last time the other person said
  the same words in this session (the last 40 turns), else "Okay" (nothing heard) or "Let me think" (an
  open question).

| Question | Centre (OK) | Left | Right | Up | Down |
|---|---|---|---|---|---|
| nothing / open | most likely phrase | Polite > | Chat > | Answers > | Needs > |
| yes or no | Yes | No > | No | Yes > | Answers > |
| two choices (Tea / Coffee) | Tea | Polite > | Coffee | Answers > | Needs > |
| three choices | 1st | 2nd | 3rd | Answers > | Needs > |
| four choices or scale options | 1st | 2nd | 3rd | 4th | Answers > |
| five | 1st | 2nd | 3rd | 4th | 5th |
| how many | the number (starts at 1), says "Two, please." | -1 | +1 | Answers > | Needs > |
| more than five | a plain row, as in section 1b | | | | |

Free positions take the categories in the file's order, up and down first. The categories and their
phrases (exactly four categories of five phrases, plus five each for "Yes >" and "No >" and the two board
centres) are in `oneletter/answer_tree.toml`; `[tree] phrases` points to another copy. A box on the glasses
shows about 17 characters.

**The counter.** On a "how many" question (built-in rules gave the number options) the fixed numbers give
way to a counter: left lowers, right raises (between 0 or 1 and 20; 0 only where "none" fits), OK says the
number as a short answer: "Two, please." when something is offered ("would you like", "do you want"),
"Two." otherwise, "None, thank you." for zero. Stepping never speaks.

**Fuller yes and no answers** (`[tree] fuller = true`, also off by default; `oneletter/fuller.py`). For a
yes-or-no question the hub asks the sentence server once, in the background, right after level one is on
screen, for a small JSON of short "Yes, ..." and "No, ..." answers written for this question. The tuned
adapter is switched off for that request (llama.cpp's `"lora": [{"id": 0, "scale": 0}]`), so it is the
untouched base model that writes them. Each answer must be one sentence of at most 32 characters and 7
words, start with yes (or no / not), use plain characters only and contain no blocked word; a category with
fewer than two good answers keeps the file's phrases. The answers fill "Yes >" and "No >" first and the
file's phrases fill the rest, answers are cached per question, a category that is open is never changed
under the user, and a late or failed request changes nothing (`[tree] fuller_timeout`, 12 s by default:
the request writes a whole JSON of ten answers, so it takes seconds rather than the fraction of a second a
suggestion takes). The pages say how many were "written by the untouched model, not measured". Not measured:
their quality, and how much the request slows suggestions typed at the same moment (it shares the sentence
server).

**Safeguards.** Nothing is said until a press chooses it; opening a category or stepping the counter never
speaks. A press within 0.5 s of a level change is ignored (`state.PAD_GUARD`), whether it comes as `pad`,
as `nav ok` or as a tap: a held or bouncing key cannot open a category and say its centre in one go. A
counter step within 0.15 s of the last one is ignored. Statistics count every press: a second-level answer
is two taps, each counter step one.

**Temple taps** stay `nav`: the left tap walks the positions (centre, left, right, up, down), the right tap
activates the highlighted one (opens a category or says an answer), the double tap goes back a level.

## 2. Pairing

Switch Bluetooth on first: on the Flipper, **Settings > Bluetooth > ON**. Then open
**Apps > Bluetooth > Remote > Keynote** (or Keynote Vertical). The Flipper now advertises itself as a
keyboard named **"Control &lt;your Flipper's name&gt;"**. The Remote app must be open while you pair, and
the official docs say to confirm the pairing on the Flipper with OK. If a six-digit code is shown on both
sides, check that they match before you confirm.

The Flipper keeps the pairing, but the keys are only sent while the Remote app is open. To move it to
another phone or laptop, use **Bluetooth Unpairing** in the Remote menu (it forgets all paired devices)
and pair again.

### With an Android phone

1. On the Flipper: Bluetooth on, Remote > Keynote open.
2. On the phone: **Settings > Connected devices > Pair new device** (the names differ slightly between
   brands). Tap **Control &lt;name&gt;**, then confirm on the phone and with OK on the Flipper.
3. Open the One Letter phone page. The arrow, Space and Backspace keys now reach the page; it turns them
   into `nav` actions (`bindKeys` in `oneletter/web/shared.js`).
4. Android hides its on-screen keyboard while a hardware keyboard is connected. One Letter has its own
   letter keys, so that is fine, except for the "word" text field. If its keyboard does not appear,
   switch on **Settings > System > Keyboard > Physical keyboard > Use on-screen keyboard** (the path
   differs between brands).

### With Linux (bluetoothctl)

```sh
bluetoothctl
[bluetooth]# power on
[bluetooth]# agent KeyboardDisplay
[bluetooth]# default-agent
[bluetooth]# scan on
# wait until a line like "[NEW] Device XX:XX:XX:XX:XX:XX Control Flipper" appears
[bluetooth]# scan off
[bluetooth]# pair XX:XX:XX:XX:XX:XX
# confirm on the Flipper with OK; answer "yes" if bluetoothctl asks to confirm a passkey
[bluetooth]# trust XX:XX:XX:XX:XX:XX
[bluetooth]# connect XX:XX:XX:XX:XX:XX
[bluetooth]# quit
```

`trust` lets it reconnect on its own next time. After connecting, the kernel adds one or more input
devices for it. Their names can be read without any special rights:

```sh
grep 'Name="Control ' /proc/bus/input/devices
```

## 3. Two ways to drive One Letter

### A. No extra software: the page gets the keys

Pair the Flipper with the **phone** (the phone page gets the keys) or with the **laptop** (the stage page
gets the keys while its browser window has the focus). The pages map `ArrowLeft/Right/Up/Down` and
`Enter` or Space to `pad` actions and `Backspace` or `Escape` to `nav back` (section 1b). Nothing has to be installed and no
password is needed. This is the default.

Caveat, not yet handled in the pages (reported to the page owners): the AC Back key that follows every
Backspace is the system Back key on Android, and in a desktop browser it is "go back". The page could
leave the site on a Back press. Until the pages guard against it, open the page as an installed app or a
full-screen tab, or press Back only where losing the page does not matter.

### B. The hub reads the remote directly (evdev)

The remote is paired with the laptop and the hub reads it from `/dev/input`, whatever window has the
focus. The hub **grabs** the device while it reads it, so the same keys do not also reach the focused
browser window (which would apply every press twice). When the Flipper drops the connection the hub
looks for it again every 2 seconds.

1. Install the optional package: `uv sync --extra remote` (it builds `evdev`).
2. Give your user read access to the remote's input device (needs your password, see below).
3. Set the name in your `config.toml`. Any part of the device name works and case does not matter, but
   every input device whose name contains it is read and grabbed, so use the full "Control <name>" of
   your Flipper. A bare "Control" is too short: on the Framework 16 it also matches the laptop's own
   "Framework Laptop 16 Keyboard Module - ANSI System Control" device, which has arrow keys.

   ```toml
   [remote]
   evdev_name = "Control Ezofo"   # your Flipper's name after "Control "
   ```

4. Start the hub as usual. It logs `remote: reading <device names>`, or one line saying why it stayed
   off (no name set, evdev not installed, no permission, or no device with that name).

#### Read access to /dev/input (needs your password)

Input devices belong to root and group `input`, so a normal user cannot read them. Pick one:

- **Only the remote (recommended).** A udev rule that gives the logged-in user access to the remote's
  devices and nothing else. Check the device name first (section 2), then:

  ```sh
  sudo tee /etc/udev/rules.d/70-oneletter-remote.rules >/dev/null <<'EOF'
  # One Letter: let the logged-in user read the Flipper Zero remote (its input devices start with "Control ")
  SUBSYSTEM=="input", KERNEL=="event*", ATTRS{name}=="Control *", TAG+="uaccess"
  EOF
  sudo udevadm control --reload
  sudo udevadm trigger --subsystem-match=input
  ```

  The file number must be below 73, because the `uaccess` tag is handled by systemd's
  `73-seat-late.rules`. Disconnect and reconnect the Flipper if it was already connected.
  `getfacl /dev/input/eventN` should then list your user.
  The rule matches any input device whose name starts with "Control "; narrow it to your Flipper's full
  name if you like.

- **Every input device.** `sudo usermod -aG input "$USER"`, then log out and back in. Simpler, but then
  every program you run can read every keyboard, including what you type in passwords.

Both need `sudo`, which asks for your password. Nothing in One Letter runs `sudo` itself.

## 4. Checking it

```sh
uv run python tools/remote_check.py --list           # input devices evdev can read, and which nav keys each has
uv run python tools/remote_check.py                  # print the nav direction for each key typed in this terminal
uv run python tools/remote_check.py --name "Control Ezofo"   # also read the remote through evdev
```

With the Flipper paired to the laptop and the terminal focused, every button press shows a `terminal`
line (what a page would get). With `--name` and read access, it also shows a `device` line; the device
is grabbed while the tool runs, so then only `device` lines appear. Press `q` to quit.

## 5. Code

`oneletter/remote.py`:

| Name | What |
|---|---|
| `KEY_NAV` | evdev key name to nav direction (the table in section 1, plus Enter, keypad Enter, Select, OK and Escape) |
| `nav_for_key(name)` | one lookup in that table |
| `KeyMapper.feed(names, value, now)` | key presses only (no releases or auto-repeat), and the Backspace + AC Back pair counted once |
| `Remote(name, on_nav)` | `await start()` returns False after one log line when it cannot run; `await stop()`; `active`, `devices` |
| `FakeRemote(on_nav)` | the same interface; `await press("left")` plays a key, for tests and demos |
| `make_remote(cfg, on_nav)` | what the hub calls; `on_nav` gets "left", "right", "up", "down", "ok" or "back" and may be a plain function or a coroutine function. `python -m oneletter` passes `Hub.pad`, which sends the five pad keys as `pad` and back as `nav` |

Sources: the Flipper Zero firmware source, `applications/system/hid_app/` (`application.fam`,
`scenes/hid_scene_start.c`, `views/hid_keynote.c`) on the `dev` branch of
github.com/flipperdevices/flipperzero-firmware, read on 28 Nov 2026; the official docs page
"HID controllers" (docs.flipper.net/zero/apps/controllers) for the menu path and pairing steps.
