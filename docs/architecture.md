# Architecture

One Letter is one Python process on the laptop (the hub) plus two web pages it serves (the phone page and
the stage page). The hub owns a single conversation state. Every input, from a page, the remote, the
glasses or the microphone, becomes an **action**. A pure reducer applies the action to the state and
returns a list of **effects**: slow work the hub has to start (ask the model, speak, listen). When that
work finishes, its result is applied to the state with a small helper that first checks whether the result
is still current. After every change the hub sends the state to all pages and redraws the glasses.

All parts were checked against the code and a run of the whole hub (`tools/demo_drive.py`) on 28 Nov 2026.
The G1 driver, the remote and live listening have not been tried on the real devices.

## Modules

```
oneletter/
├── __init__.py    APP_NAME = "One Letter" (the one place the name is set), __version__
├── __main__.py    python -m oneletter [--config PATH] [--fake-llm] [--no-mic] [--no-voice] [--lan]
├── config.py      one dataclass per TOML section, built-in defaults, strict validation
├── text.py        letters, matching, the trained input format, the display form
├── state.py       the state, the reducer, focus rules, statistics (pure, no I/O)
├── phrases.py     the user's own sentences in SQLite
├── llm.py         client for the local model server, GBNF grammar builder, fake model
├── engine.py      suggestions, word alternatives, answer buttons
├── hub.py         aiohttp app: pages, WebSocket, pairing, wiring of all services
├── net.py         LAN address, pairing token, QR code
├── stt.py         microphone, voice activity detection, transcription
├── tts.py         voices (espeak-ng, Piper, Gradium Phonon), cache, playback
├── remote.py      optional evdev reader for a Bluetooth remote
├── glasses/       layout.py (pure renderer), sim.py (stand-in), g1.py (Even Realities G1 over BLE)
└── web/           phone.html/js/css, stage.html/js/css, shared.js
```

Every service has a fake (`FakeLLM`, `FakeListener`, `FakeSpeaker`, the `sim` glasses), so the hub and the
tests run without models or hardware.

### text.py

The rules here must match the ones that built the training data, or the model sees inputs it was never
trained on.

- `normalise(sentence)`: lower case, curly apostrophes made straight, hyphens to spaces; every other
  character outside a-z, apostrophe and space becomes a space (so "3pm" gives `pm`); apostrophes at word
  edges are stripped; contractions typed without the apostrophe get it back (`dont` gives `don't`).
- `clean_token(raw)`: one whole word from user input, or `None` when nothing usable is left, when it is more
  than one word, or when it is longer than `MAX_WORD` (24) characters.
- `matches(tokens, words)`: same length; a one-letter token must be the first letter of its word; a longer
  token must equal its word.
- `user_message(heard, tokens)`: exactly `Heard: <heard or (nothing)>\nTyped: <tokens>`, the trained
  format. Runs of whitespace in `heard` become one space.
- `display(words)`: the form for the screen and the voice: first letter upper case, `i`, `i'm`, `i'll`,
  `i'd`, `i've` capitalised, and a final `?` when the first word is a question word or an auxiliary verb
  (including negative contractions such as `don't`), else `.`.
- `keys_cost(tokens)`: key presses needed to type the tokens.

At most `MAX_TOKENS` (12) tokens can be typed in one sentence.

### phrases.py

`PhraseStore` keeps every sentence the user has spoken in SQLite, with a count and the time of last use.
`match(tokens)` returns the stored sentences that fit the typed tokens, most used first, then most recent.
All SQL is parameterised.

### llm.py and engine.py

`LlamaServer` sends OpenAI-style chat requests to the local llama.cpp server with extra fields: a GBNF
`grammar`, a `seed`, `cache_prompt: true` and thinking turned off. `build_grammar(tokens)` forces one
lower-case word per token: a letter token must start its word, a whole-word token is literal. For
`["i", "w", "coffee"]`:

```
root ::= w0 " " w1 " " w2
w0 ::= "i" rest
w1 ::= "w" rest
w2 ::= "coffee"
rest ::= [a-z']*
```

`SuggestionEngine`:

- `suggest(heard, tokens)`: at most one matching sentence from the phrase store goes first (source
  `phrase`) when nothing was heard, or when the model also wrote that sentence for the heard line;
  otherwise the model's best guess is first and the said-before sentence second. Then the model: one greedy request and ONE request for `samples` sampled completions
  (`"n"`, so the prompt is processed once), in parallel, both with the grammar (`sampling = "greedy+n"`;
  `"n"` and `"separate"` are the measured alternatives, see `eval/README.md`). A round stops after
  `suggest_budget` (1.5 s) with what has arrived. With the optional `early` callback, when fewer than three
  sentences came back the engine hands those over at once and asks once more at temperature 1.2 for the
  empty rows. Each answer is normalised; answers that do not match the tokens are
  dropped; the rest are counted and ordered by how often they came back (the greedy one wins ties); the
  list is filled up to three. If the model is missing or times out, only the phrase matches are returned.
  The system prompt is the model contract's task description, verbatim.
- `alternatives(heard, tokens, words, index)`: one request for eight sampled completions (`"n": 8`, at most
  `alt_budget`, 2 s) in which the words before `index` are fixed to the ones already shown; the distinct words at `index`, most frequent first, without the
  current one.
- `buttons(heard)`: with the answer-buttons model (the tuned Qwen3.5-0.8B on llama.cpp, port 8082, alias
  `quick-replies`), a JSON answer that is parsed and validated. Without it,
  or when it fails, built-in rules: a question with " or " (not in phrases such as "more or less") gives
  `choice` buttons with the offered options; a sentence that starts with an auxiliary verb or ends in a
  tag ("do you", "isn't it", "right") gives `yes_no`; anything else is `open` (no buttons).

### stt.py, tts.py, remote.py, glasses/

- `Listener` runs the capture command (`pw-record`, raw 16-bit 16 kHz mono), finds utterances with an
  energy threshold that adapts to the room, and sends each utterance as an in-memory WAV to the loaded
  recogniser (`[stt] server`, whisper.cpp's `whisper-server` on 127.0.0.1:8085; only addresses on this
  laptop are accepted). After 0.3 s of silence the utterance is already sent; if nobody speaks before the
  full wait (`silence_seconds`) ends, that early transcript is used. When the server is not reachable it
  is not tried again for 20 s and the per-utterance transcribe command is used (Whisper through
  `voxtype-vulkan transcribe` by default). It drops empty or noise-only results and passes
  the text to the hub as `on_utterance(text, ended_at)`, where `ended_at` is `time.monotonic()` at the
  last loud frame (for `timing.heard_ms`); the hub turns it into a `heard` action. The hub mutes it while the voice plays, so the
  app does not hear itself.
- `Speaker.say(text, on_start)` makes a WAV with the chosen back end (Gradium Phonon through
  `tools/setup_phonon.sh`, Piper, or espeak-ng as the fallback), caches it by a hash of back end, voice and
  text, calls `on_start(seconds)` just before playback (the hub mutes the listener there for exactly the
  audio length), plays it with `pw-play`, and returns when playback ends. The quick replies are cached at
  start. While suggestions or answer buttons are shown, the hub prepares their audio in the background,
  one sentence at a time, starting 50 ms after they appear; typing on stops it, and a choice reuses the
  sentence being prepared, so the chosen one plays at once.
- `remote.py` turns arrow keys, Enter/Space and Backspace/Escape from a named input device into `nav`
  actions. If evdev, the device or the permission is missing, it logs one line and stays off.
- `glasses/layout.py` `render(state, width=38, lines=5)` turns the state into at most 5 plain ASCII lines
  of at most 38 characters: `< ` and what was heard; then either the sentence with the word being corrected
  in `[brackets]` and its alternatives, or the answer buttons with the focused one in `[brackets]`; then up
  to three suggestions with the focused one marked `>`; while speaking, a last line `>> ` and the
  sentence. `sim.py` only keeps the lines (the stage page mirrors them); `g1.py` sends them to the G1 over
  Bluetooth LE with `bleak`, following the published protocol, and passes taps on the glasses to the hub
  as `nav` actions.
- `glasses/scene.py` `render_scene(state)` is the draw list for Glassly's firmware: text, rounded outlines
  and fills on a 640 x 200 canvas. `g1cfw.py` connects to both arms, calls `pair()` (the firmware hangs up
  on a host that is not bonded), keeps the scene each arm's frame holds and sends only the difference
  (`cfwproto.compile_update`, mode `outline` by default: a focus move redraws only the outlines), always
  the newest scene once the last one is acknowledged. `last_ms` is the time from a scene being handed over
  until both arms acknowledged it. Temple taps: right single = `ok`, left single = `right`, double =
  `back`, triple = `down`. `make_glasses(cfg)` picks the driver from `[glasses] driver` and falls back to
  the simulator with one log line.

All subprocesses get argument lists, never a shell.

## The state

`state.State`, sent to the pages as `to_json(state)`:

| Field | Meaning |
|---|---|
| `heard` | `{text, at}`: what the other person said last, or `null` |
| `listening` | the microphone is on |
| `buttons` | `{kind, options}` with `kind` `yes_no`, `choice` or `open`, or `null` |
| `typed` | the tokens typed so far: a lower-case single letter is the first letter of a word; an upper-case single letter ("I", "A") is a settled one-letter word; longer tokens are whole words |
| `suggestions` | up to three `{words, text, source}`; `text` is the display form, `source` is `phrase` or `model` |
| `pending` | suggestions are being computed; the old ones stay visible until the new ones arrive |
| `alternatives` | `{suggestion, word, options, pending}` while a word is being corrected, else `null` |
| `focus` | `{row, index}` with `row` `alternatives`, `buttons`, `suggestions` or `quick`, or `null` (nothing highlighted) |
| `speaking` | the sentence being spoken, or `null` |
| `history` | the last 40 turns `{who, text, at}`, `who` is `other` or `me` |
| `stats` | `keys`, `taps`, `chars_spoken`, `sentences`, and `saved` = 1 - (keys + taps) / chars_spoken (`null` until something was spoken; it can be negative) |
| `version` | goes up by one whenever `typed` or `heard` changes |
| `glasses` | `{driver, connected, lines, scene}`: the lines and the draw list currently on the glasses (`scene` is an empty list when there is none) |
| `timing` | `{suggest_ms, alternatives_ms, buttons_ms, speak_ms, glasses_ms, heard_ms}`: the last measured delay of each step in ms, or `null`; the stage page shows them |
| `services` | `{sentence_model, buttons_model, stt, tts, offline}`: what is running; `offline` is true when every model endpoint in the config is on this machine (the hub does not probe the internet) |

The state also has `heard_version` (not sent to the pages): the version at which `heard` last changed.

## Actions

Each action is a JSON object with a `type`. `reduce(state, action, now)` validates it (types, allowed
values, lengths; a malformed action raises `ValueError` and changes nothing), changes the state and returns
the effects.

| Action | Fields | What it does | Effects |
|---|---|---|---|
| `key` | `letter` a-z | append the letter (ignored past 12 tokens); `keys += 1`; close alternatives | `("suggest",)` |
| `word` | `text` | one whole word, cleaned with `clean_token`; `keys += len` | `("suggest",)` |
| `backspace` | | drop the last token; with none left, clear the suggestions | `("suggest",)` if tokens remain |
| `clear` | | empty `typed`, suggestions and alternatives | |
| `choose` | `index` | pick a suggestion; `taps += 1` | `("speak", text, words)` |
| `button` | `index` | pick an answer button; `taps += 1` | `("speak", label, None)`, label with its first letter upper case |
| `quick` | `id` | one of `yes`, `no`, `thanks`, `hold`, `sorry`, `again`; `taps += 1` | `("speak", spoken text, None)` |
| `correct` | `suggestion`, `word` | open alternatives for that word; `taps += 1` | `("alternatives", suggestion, word)` |
| `alt` | `index` | take an alternative: `typed` becomes the suggestion's words before the position, the chosen word, then the original tokens after it; `taps += 1` | `("suggest",)` |
| `nav` | `dir`: left, right, up, down, ok, back | move or use the focus (below) | whatever the activated item returns |
| `heard` | `text`, 1 to 300 characters | set `heard`, add a turn for the other person, clear the buttons, close alternatives | `("buttons", text)`, and `("suggest",)` if tokens are typed |
| `drop_heard` | optional `at`: the heard line's `at` as the page saw it (a number) | forget `heard` and its turn, clear the buttons, close alternatives; nothing when nothing was heard; refused when `at` names an older line (a newer one is kept). Never speaks. Phone: the x on the heard box; stage: the x or the Delete key | `("suggest",)` if tokens are typed (from the letters alone) |
| `listen` | `on` true/false | set `listening` | `("listen", on)` |
| `speak` | `text`, 1 to 300 characters | free text typed in full; `keys += len(text)` | `("speak", text, None)` |

The quick replies: Yes ("Yes."), No ("No."), Thanks ("Thank you."), One moment ("One moment, please."),
Not that ("Sorry, that is not what I meant."), Say again ("Could you say that again, please?").

After an `alt`, whole words in `typed` stay whole words; a one-character word such as "i" or "a" becomes a
letter token again, because the trained format cannot express a one-character whole word.

### Results of slow work

The hub applies results with these helpers, which return `False` and change nothing when the result is
stale:

- `set_suggestions(state, version, suggestions)`: only if `version` is still the current version. Closes
  any open alternatives (their indexes point into the old list) and focuses the first suggestion.
- `set_buttons(state, version, buttons)`: only if nothing newer was heard since `version` (typing does not
  make answer buttons stale). Focuses the first button when nothing is typed.
- `set_alternatives(state, version, options)`: only if the version is current and the alternatives are
  still open. `correct` does not change the version, so the hub cancels an older alternatives task when a
  new `correct` arrives.
- `spoken(state, text, words, now)`: called when the voice starts. Adds a turn for the user, counts the
  characters and the sentence, empties `typed`, suggestions, alternatives and buttons, resets the focus,
  and sets `speaking`. `done_speaking(state)` clears `speaking` when the audio ends.

### Focus rules

The rows that exist, top to bottom: `alternatives` (only while open, and then it is the only row),
`buttons` (when there are options and the kind is not `open`), `suggestions` (when there are any), `quick`
(always).

- With no focus, or focus on a row that has gone, the first `nav` of any kind (`ok` too) only puts the
  focus on the first item of the top row. It never speaks.
- `left` / `right` move within the row and wrap around.
- `up` / `down` move between rows, do not wrap, and keep the index in range.
- `ok` activates the focused item exactly as `choose`, `button`, `quick` or `alt` would.
- `back` closes the alternatives if open, else removes the last typed token, else does nothing. Closing the
  alternatives puts the focus back on the suggestion being corrected.

## The hub and the WebSocket protocol

`python -m oneletter` starts one aiohttp process. It binds to 127.0.0.1, or to all interfaces with `--lan`.

| Route | What |
|---|---|
| `GET /` | the phone page |
| `GET /stage` | the stage page |
| `GET /static/...` | files from `oneletter/web/` |
| `GET /ws` | the WebSocket |
| `GET /qr.svg` | QR code of the phone URL (made with segno) |
| `GET /api/health` | `{"ok": true}` |
| `GET /<name>.js`, `/<name>.css` | the same files as `/static/`, for pages loaded by a relative path |

Every response carries a Content-Security-Policy that allows only same-origin scripts, plus nosniff,
no-referrer and `X-Frame-Options: DENY`. The WebSocket checks that the Origin header is the hub itself.

**Pairing.** In LAN mode the hub keeps a random token in `$XDG_STATE_HOME/oneletter/pairing-token`
(default `~/.local/state/oneletter/`; folder 0700, file 0600) and reuses it on every start, so a paired phone
needs no new scan after a restart; `--new-pairing` replaces it, and a file that is malformed, not a plain file
or readable by other users is replaced too. Without `--lan` the token is made per run and not kept. Requests
from 127.0.0.1 need none. Any other client must present it once as `?t=<token>`, which sets a cookie
(HttpOnly, SameSite=Lax, so that a link opened from a QR scanner works; kept 30 days) and redirects to the
bare path so the token leaves the address bar; without it the answer is 403. In LAN mode the hub
prints the phone URL with the token, logs it once as `phone address: ...`, and the stage page shows it as a
QR code.

**Messages** are JSON text frames.

Server to page:

```json
{"type": "hello", "app": "One Letter", "quick": [{"id": "yes", "label": "Yes"}, ...], "keyboard": "qwerty"}
{"type": "state", "state": { ...to_json(state)... }}
{"type": "error", "message": "letter must be one of a-z"}
```

`hello` is sent on connect, followed by the state. `state` is sent after every change. `error` answers an
action that failed validation.

Page to server: one action object per frame, exactly as in the actions table, for example:

```json
{"type": "key", "letter": "w"}
{"type": "correct", "suggestion": 0, "word": 2}
{"type": "nav", "dir": "ok"}
```

**Effects.** `("suggest",)` starts `engine.suggest` for the current version, cancelling an older one, and
applies the result with `set_suggestions`. After a key, word, backspace or nav the hub first waits 80 ms
for the next key (a newer key cancels the round, even one already at the model); a tap on an alternative
and a newly heard sentence ask at once. The hub passes `early`, so a short first list is shown at once and
the filled one replaces it. `("buttons", text)` and `("alternatives", s, w)` work the same
way with `engine.buttons` and `engine.alternatives`. `("speak", text, words)` calls `spoken`, records the
words (or `normalise(text)`) in the phrase store, mutes the listener for the length of the audio, and plays
it. `("listen", on)` starts or stops the listener. After every action and every finished effect the hub
sends the state to all pages (bursts merged into one message). A driver with `show_scene` (Glassly) gets
each new scene at once; the driver itself skips stale ones. A text-only driver gets `glasses.show(render(state))`
at most three times a second, only when the lines changed. `state.glasses.lines` is rendered
before every send, so the stage mirror is always current.

## From a key press to a spoken sentence

The other person has asked "Do you want something to drink?" and the user types `i w l a c o t p`:

1. The listener hears the question, the loaded Whisper model transcribes it, and the hub reduces
   `{"type": "heard", "text": "Do you want something to drink?"}`. The version goes up, the other person's
   turn is added, and the effect `("buttons", text)` starts. The question starts with "do", so the rules
   give Yes / No buttons; they appear on the phone, the stage page and the glasses.
2. The user wants more than yes or no and presses `i` on the phone. The page sends
   `{"type": "key", "letter": "i"}`. The reducer appends `i`, counts one key, sets `pending`, bumps the
   version and returns `("suggest",)`. The hub sends the new state at once, so the letter shows before any
   model work.
3. The hub starts `engine.suggest(heard, ["i"])` for this version. Each further key bumps the version and
   cancels the older task, so only the latest letters are worked on.
4. After the last key, the engine checks the phrase store for a sentence that fits `i w l a c o t p`, then
   sends the system prompt and

   ```
   Heard: Do you want something to drink?
   Typed: i w l a c o t p
   ```

   to the llama.cpp server: one greedy request and one request for six samples, each with the grammar for
   these eight tokens. The answers are normalised, checked with `matches`, counted, and the top three become
   suggestions, for example "I would like a cup of tea please."
5. `set_suggestions` accepts them because the version has not moved, focuses the first one, and the hub
   sends the state and redraws the glasses.
6. If a word is wrong, a tap on it sends `correct`; the engine finds other words with the same first
   letter that fit the sentence; a tap on one sends `alt`; the typed line becomes the shown words up to
   that point plus the remaining letters, and new suggestions are computed around the choice.
7. The user taps "Say", or presses OK on the Flipper Zero with the focus on the suggestion. The reducer
   returns `("speak", "I would like a cup of tea please.", [...words])`.
8. The hub calls `spoken`: the user's turn is added, the counters go up, the typed line, the suggestions and
   the buttons are emptied. The sentence is recorded in the phrase store, the listener is muted for the
   length of the audio, and the voice plays it. Next time `i w l a c o t p` is typed, this sentence is
   offered first.

## Design rules

These come from the author and the code must not break them:

1. **Answer without typing when possible.** When the other person stops speaking, answer buttons appear:
   Yes / No, or the choices they offered.
2. **One letter per word** for everything else. A longer token is a whole word typed in full. The app never
   asks for several letters of a word.
3. **Nothing is spoken until the user chooses it.** The first navigation press only shows the focus. One
   action says "Sorry, that is not what I meant."
4. **Hold the turn:** one action says "One moment, please."
5. **The user's own sentences come first:** sentences said before rank above the model's guesses, except
   after a heard line the model's guess does not share: then the model's best guess is first and the
   sentence said before is second, so a drink is not ordered again when the bill is asked.
6. **A wrong guess is fixed by tapping the wrong word**, choosing another word with the same first letter,
   and letting the rest re-form.
7. **Three suggestions, in fixed places.**

And for the code:

- Offline at run time: no CDN, web font, analytics or remote API. The only network use is the model server
  on 127.0.0.1, Bluetooth, and the phone on the local network.
- Every inbound WebSocket or HTTP message is validated; pages set text with `textContent`, never
  `innerHTML`; subprocesses get argument lists; no `eval`, `exec` or `pickle`; SQL is parameterised.
- The reducer is pure (no I/O, no clock, no randomness), so the whole interaction logic is tested without a
  model or a device.
