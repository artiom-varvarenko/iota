# The remote: a Flipper Zero as a Bluetooth selector

One Letter can be driven with six keys: left, right, up, down, OK and back. They move the highlight
between the answer buttons, the three suggestions, the word alternatives and the quick row, and OK says
the highlighted item. Any Bluetooth device that shows up as a keyboard and sends arrow keys works. We use a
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
| Up | Up Arrow | `KEY_UP` | `ArrowUp` | `nav up` |
| Down | Down Arrow | `KEY_DOWN` | `ArrowDown` | `nav down` |
| Left | Left Arrow | `KEY_LEFT` | `ArrowLeft` | `nav left` |
| Right | Right Arrow | `KEY_RIGHT` | `ArrowRight` | `nav right` |
| OK | Space | `KEY_SPACE` | `" "` | `nav ok` |
| Back, short press | Backspace, then the consumer key "AC Back" | `KEY_BACKSPACE`, then `KEY_BACK` | `Backspace`, then (Chrome) `BrowserBack` | `nav back` (once) |
| Back, long press | nothing (releases all keys) | | | |

The arrows and OK are held down while the button is held and released with it. Back is one quick press
and release of Backspace followed by one of AC Back. **One Back press therefore arrives as two keys.**
`oneletter/remote.py` counts them as one: a second back from a different key within 0.25 s is dropped.
The AC Back key is also the system Back key on Android and the browser Back key on Linux; see the
caveat in section 3.

How to leave Keynote mode on the Flipper: press and hold Back (not checked on a device).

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
gets the keys while its browser window has the focus). The pages map `ArrowLeft/Right/Up/Down`,
`Enter` or Space, and `Backspace` or `Escape` to `nav` actions. Nothing has to be installed and no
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
| `make_remote(cfg, on_nav)` | what the hub calls; `on_nav` gets "left", "right", "up", "down", "ok" or "back" and may be a plain function or a coroutine function |

Sources: the Flipper Zero firmware source, `applications/system/hid_app/` (`application.fam`,
`scenes/hid_scene_start.c`, `views/hid_keynote.c`) on the `dev` branch of
github.com/flipperdevices/flipperzero-firmware, read on 28 Nov 2026; the official docs page
"HID controllers" (docs.flipper.net/zero/apps/controllers) for the menu path and pairing steps.
