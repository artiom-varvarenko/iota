# One Letter

One Letter is for people who cannot speak. The user types only the first letter of each word. A small
language model running on the laptop has also heard what the other person just said, and it writes the
sentence the user most likely means. Nothing is said until the user picks a sentence, and then the laptop
speaks it.

Example: the other person asks "Do you want something to drink?". The user types `i w l a c o t p`, and
the app offers "I would like a cup of tea please".

Everything runs with no internet. The only network traffic is the local model server on 127.0.0.1,
Bluetooth to the glasses and the remote, and the phone talking to the laptop on the local network.

Built at BIG BERLIN HACK, 28 and 29 November 2026, for the distil labs track "Going Offline". English
only in this version. "One Letter" is a working title.

## Who it is for

People who understand speech and can read, but cannot speak: for example after a stroke, with ALS or
motor neurone disease, after a laryngectomy, or with a tracheostomy. Typing a full sentence letter by
letter is slow, and conversations do not wait. One Letter cuts the typing down to one key per word, and
to no keys at all when the other person asked a yes/no question or offered choices.

## How it works

```
   other person speaks
           |
           v
  +-----------------+     transcript     +-------------------------------------------+
  | laptop mic      | -----------------> |  hub on the laptop (python -m oneletter)  |
  | Whisper (local) |                    |                                           |
  +-----------------+                    |  state + reducer       phrase store       |
                                         |  (what was heard,      (sentences the     |
  +-----------------+   letters, taps    |   typed letters,        user said before, |
  | phone page      | <----------------> |   suggestions)          SQLite)           |
  | (keyboard)      |     WebSocket      |        |                                  |
  +-----------------+                    |        v                                  |
                                         |  suggestion engine --> llama.cpp server   |
  +-----------------+   left/right/ok    |                        on 127.0.0.1       |
  | Flipper Zero    | -----------------> |                        (tuned Qwen3.5)    |
  | (BT keyboard)   |                    |        |                                  |
  +-----------------+                    |        v                                  |
                                         |  voice (espeak-ng / Piper / Phonon)       |
  +-----------------+   lines of text    |        |                                  |
  | Even Realities  | <----------------- |        +--> laptop speaker                |
  | G1 glasses      |   Bluetooth LE     |                                           |
  +-----------------+                    +-------------------------------------------+
                                                   |
                                                   v
                                          stage page (big screen)
```

1. The other person speaks. The laptop microphone records the utterance and Whisper transcribes it on the
   laptop. (For demos without a microphone, the stage page has a field to type what was "heard".)
2. If it was a question with obvious answers ("tea or coffee?", "are you cold?"), answer buttons appear at
   once: Yes / No, or the choices that were offered. One tap answers.
3. Otherwise the user types one letter per word on the phone. A token longer than one letter is a whole
   word typed in full, for names or rare words.
4. After every key press the hub asks the model for the sentence. It runs one greedy completion and several
   sampled ones in parallel, each forced by a grammar to have one word per typed token starting with that
   letter. The answers are counted, and the three most frequent are shown. A sentence the user has said
   before that fits the letters is shown first.
5. If a suggestion is nearly right, the user taps the wrong word, picks another word with the same first
   letter, and the rest of the sentence is formed again around it.
6. The user picks a sentence (a tap on the phone, or OK on the remote). Only then is it spoken. The
   sentence is stored, so it ranks first the next time.

The glasses show what was heard and the reply options in the user's view. The Flipper Zero, held at the
side, moves the focus and picks an option. A quick row is always there: Yes, No, Thanks, One moment ("One
moment, please."), Not that ("Sorry, that is not what I meant.") and Say again.

More detail: [docs/architecture.md](docs/architecture.md).

## What runs where

| Device | What runs on it |
|---|---|
| Laptop | The hub (Python, aiohttp), the sentence model in a local llama.cpp server, speech recognition (Whisper), the voice, the phrase store, the stage page in a browser |
| Phone | A web page served by the laptop: the keyboard, the suggestions, tap-to-correct, the answer buttons, the quick row. No app to install, no model on the phone in this version |
| Even Realities G1 glasses | Only a display: they show lines of text sent by the laptop over Bluetooth LE |
| Flipper Zero | Its stock Bluetooth remote app, which acts as a keyboard with arrows, OK and back |

## Scores

Measured on the distil labs platform on 28 November 2026. The sentence model was scored on a test set of
198 reviewed rows; the score is the exact sentence on the first guess.

| Model | Untouched | Tuned |
|---|---|---|
| Qwen3.5-0.8B | 0.0% | 38.9% (5 epochs, 19,907 training rows) |
| Qwen3.5-2B | 2.0% | 44.4% (5 epochs, 19,907 training rows) |
| Qwen3.5-4B | 6.6% | **51.5%** (5 epochs, 19,907 training rows) |
| Teacher, zai.glm-5.3-low-thinking | | 44.9% and 42.9% (two runs) |
| Gemini 3.8 Flash | | 52.0% |

The tuned 4B by situation: the other person spoke first 60.6%; the user starts with nothing heard 31.1%;
letters only 48.3%; one or two whole words typed 61.2%; 2 to 4 words 55.6%; 5 to 6 words 57.6%; 7 to 9
words 41.2%.

The tuned 2B by situation: the other person spoke first 50.4%; the user starts with nothing heard 31.1%;
letters only 38.9%; one or two whole words typed 61.2%; 2 to 4 words 51.1%; 5 to 6 words 51.8%; 7 to 9
words 30.9%.

Answer buttons were scored on a test set of 346 reviewed rows. The score is an exact match of the whole JSON
answer: the kind of answer and every option. The students were trained on 4,000 rows.

| Model | Untouched | Tuned |
|---|---|---|
| Qwen3.5-0.8B, 3 epochs (the one the app is set up for) | 21.4% | **94.8%** |
| Qwen3.5-0.8B, 5 epochs | 22.0% | 94.5% |
| Qwen3.5-2B, 3 epochs | 35.0% | 94.2% |
| Teacher, zai.glm-5.3-low-thinking | | 92.5% (two runs) |
| Gemini 3.8 Flash | | 90.2% |

Tuning lifts the 0.8B by 73 points, and all three tuned students score above the teacher and Gemini 3.8 Flash.

On the laptop, the tuned 0.8B (3 epochs) ran in llama.cpp's Vulkan build on port 8082 with the built-in rules
covering its 2 unusable answers. On the same 346 rows it got 94.8% exact, at 0.144 s per request (median)
(`eval/results/buttons_qr-0.8b-tuned-vulkan.md`). The app uses it only when it is served and `[buttons]`
points at it with `enabled = true` (setup step 3), as `config.example.toml` does. The untouched qwen3.5:4b
in Ollama scored 83.2% exact with the rules. Whenever no model answers, the built-in rules alone are the
fallback (82.9%). See `models/README.md`.

Even the large cloud model gets the exact sentence on the first guess only about half the time on this
test set (52.0%). That is why the app shows three suggestions and lets the user correct one word with a tap.

Measured on the laptop through the app's own suggestion path (tuned 2B, 8-bit, CPU; one greedy and six
sampled answers per round, each forced by a grammar to fit the typed letters; empty phrase store), on the
same 198 rows with `uv run python eval/local_score.py` (`eval/results/local_score_2b-q8-lora.md`):

| Tuned 2B on the laptop | Rows | Exact, first suggestion | Exact, any of the three |
|---|---|---|---|
| All | 198 | 47.0% | 55.1% |
| The other person spoke first | 137 | 51.1% | 58.4% |
| The user starts | 61 | 37.7% | 47.5% |
| Letters only | 149 | 39.6% | 50.3% |
| With whole words | 49 | 69.4% | 69.4% |

A simulated careful user (`uv run python eval/keypress_sim.py`, `eval/results/keypress_sim_2b-q8-lora.md`)
types the letters, takes the exact sentence if it is among the three, otherwise taps the first wrong word of
the top suggestion and picks the right word from the alternatives or types it in full. On the 198 rows it
needed 10.9 presses and taps per sentence where typing the sentence in full takes 26.2 characters: 58.5%
fewer. 55.1% of sentences were right at first look, 43.9% were fixed by taps, 1.0% were typed in full.

Platform ids, sentence model: tuned 4B `6c3bc265-bcce-4a2b-8a2d-05ba49f9de49`, tuned 2B
`de517c36-06ba-41d7-bb58-e3912cd9edb9`, tuned 0.8B `c43b0bc2-e1ae-4c6b-99e2-1f222dffed58`. Answer buttons:
tuned 0.8B, 3 epochs `fae7eb3c-3846-40b2-8643-3ab4e49533c5` (the one the app is set up for), tuned 0.8B,
5 epochs `c1a7cc4d-3257-4651-8373-ad8e30515181`, tuned 2B, 3 epochs `749187d2-3b99-4c63-a579-3fa8dabd374f`.

## How the models were trained

The models were trained on the [distil labs](https://www.distillabs.ai/) platform, which tunes a small
"student" model on data written by a large "teacher" model.

- **The task.** Input is two lines: `Heard:` what the other person said, or `(nothing)`, and `Typed:` the
  tokens separated by spaces, where a single letter is the first letter of a word and a longer token is a
  whole word. Output is the sentence in lower case with no punctuation except apostrophes, so an exact
  match is a fair score. The full task description is the model's system prompt and is kept verbatim in
  `models/`; changing it would void every score.
- **The data.** The teacher (zai.glm-5.3-low-thinking) wrote the sentences on the platform. A script then
  threw away the teacher's own `Typed:` line and computed it from the sentence with code. A large model
  often miscounts words or gets a first letter wrong; computing the letters from the sentence makes every
  label exact, so the student never learns from a row where the letters and the sentence disagree. The
  app uses the same rules (`oneletter/text.py`) to read what the user types, so the model sees inputs in
  the form it was trained on.
- **The test set** was reviewed by hand. No test sentence appears in the training data.
- **The students** are Qwen3.5 models of 0.8, 2 and 4 billion parameters, tuned for 5 epochs on 19,907 rows.
  The tuned 4B is the most accurate (51.5%, level with Gemini 3.8 Flash). The app is set up for the tuned
  2B; the 4B has not been run on the laptop yet.
- **Answer buttons** are a second task (`Heard:` in, a small JSON object with the kind of answer and the
  options out). Qwen3.5 students of 0.8 and 2 billion parameters were tuned on 4,000 rows for 3 or 5
  epochs. All of them reach 94.2% to 94.8% exact, above the teacher (92.5%).

## Setup

Each step below says how far it was checked on the build laptop (Framework 16, Arch Linux, 28 November 2026).

Needs: Linux with PipeWire (`pw-record`, `pw-play`), [uv](https://docs.astral.sh/uv/), Python 3.12 or newer,
`espeak-ng` for the fallback voice. The project was built on Python 3.14.

1. Install (checked from a clean copy: `uv sync`, then the whole test suite passes):
   ```bash
   git clone <this repo> && cd <repo>
   uv sync                      # aiohttp, bleak, segno, plus the dev tools
   uv sync --extra remote       # optional: evdev, for reading a Bluetooth remote on the laptop
   uv run pytest -q             # the test suite
   cp config.example.toml config.toml
   ```
2. Get and serve the sentence model. The scripts under `models/runtime/` download llama.cpp and the model
   files (every download resumes after a network drop), convert the tuned adapter to GGUF and start
   `llama-server` on 127.0.0.1:8081 with `--jinja` and thinking turned off. See `models/README.md` for the
   commands. Model files and llama.cpp are not in this repo. Without this step the hub still runs and
   suggests only the user's own sentences.
3. Answer buttons. The tuned model (Qwen3.5-0.8B, `fae7eb3c-...`) is served by
   `models/runtime/serve_gpu.sh <runtime dir> buttons` on 127.0.0.1:8082 under the name `quick-replies`,
   and `config.example.toml` uses it. The tuned 4B sentence model is served the same way with the role `4b`
   on 127.0.0.1:8083, which `config.example.toml` also uses; the 2B on the CPU (step 2, port 8081) is the
   fallback. In every setup the built-in rules are the fallback for the buttons, and
   `[buttons] enabled = false` uses the rules alone. All three were measured; see `models/README.md`.
4. The voice (checked): `tools/setup_phonon.sh` installs Gradium's on-device Phonon model next to the repo
   (about 65 MB, resumable) and `config.example.toml` selects it. Test it with
   `uv run python tools/say.py --backend phonon "I would like a cup of tea, please."`. Where Phonon is
   missing the app falls back to `espeak-ng` and logs one line.
5. Start the hub (checked):
   ```bash
   uv run python -m oneletter --config config.toml            # models, microphone and voice
   uv run python -m oneletter --fake-llm --no-mic --no-voice  # no model, microphone or voice needed
   uv run python -m oneletter --config config.toml --lan      # let the phone connect over the local network
   ```
   It prints the phone URL, the stage URL and the QR code URL. `--port` changes the port (default 8765).
   `uv run python tools/demo_drive.py --port 8765` plays a whole conversation against a running hub over its
   WebSocket and checks the state after every step.
6. Open the pages (checked in a headless browser and over the LAN with a second address; not yet on the
   phone). On the laptop open `http://127.0.0.1:8765/stage`. On the phone, start the hub with `--lan` and
   open the printed URL, or scan the QR code on the stage page. The URL holds a pairing token; any client
   other than the laptop itself gets a 403 without it. `/stage?demo=1` and `/?demo=1` play a scripted demo
   with no model.
7. Listening (checked on recorded speech, not yet on a live voice). Set `[stt] enabled = true` in
   `config.toml`, or use the microphone toggle on the phone. The default command transcribes with Whisper
   large-v3-turbo through Voxtype's `voxtype-vulkan transcribe`; any command that takes a 16 kHz mono WAV and
   prints the text can be put in `[stt] transcribe`. `uv run python tools/listen_check.py --help` explains
   how to pick the microphone and tests it.
8. The glasses (not yet tried in the running app on a real pair). For a pair on Glassly's custom firmware
   (G1CFW, which is what the build pair runs), take the glasses out of the case and close the Glassly
   phone app. Run `uv run python tools/glasses_cfw_check.py`, then set `[glasses] driver = "g1cfw"`. See
   [docs/glasses-glassly.md](docs/glasses-glassly.md). The stock screens do not draw on that firmware, so
   the `g1` driver and `tools/glasses_check.py` show nothing there. For a pair on the stock Even Realities
   firmware (untested), set `[glasses] driver = "g1"` and run `uv run python tools/glasses_check.py` with
   the phone's Bluetooth off. Without glasses, the `sim` driver mirrors the display on the stage page. See
   `docs/hardware.md`.
9. The remote (not yet tried on a real Flipper Zero). Start Apps > Bluetooth > Remote on the Flipper Zero
   and pair it with the phone or the laptop. It acts as a keyboard, and both pages turn arrow keys,
   Enter/Space and Backspace/Escape into navigation, so no extra software is needed. To read it on the
   laptop when no page has the keyboard focus, set `[remote] evdev_name` to its full device name
   (`Control <name>`); this needs `uv sync --extra remote` and read access to the input device.
   `uv run python tools/remote_check.py --list` tests it. See `docs/remote.md`.

## External tools and APIs

| Tool or API | Used for | At run time? |
|---|---|---|
| distil labs platform | Writing training data with the teacher model, evaluating the teacher and the untouched students, tuning the students, hosting the trained models for download | No |
| distil labs command line tool (`distil`) | Uploading the task and data, starting trainings and evaluations, downloading the tuned model | No |
| Google Gemini 3.8 Flash | The large cloud model in the score table, run as a teacher evaluation on the distil labs platform. Not used by the app | No |
| llama.cpp (`llama-server`, `convert_lora_to_gguf.py`) | Converting the tuned adapter to GGUF and serving it on 127.0.0.1 with an OpenAI-compatible API; the hub uses its `grammar` field (GBNF) to force one word per typed letter | Yes |
| Whisper large-v3-turbo through Voxtype (`voxtype-vulkan transcribe`) | Turning what the other person said into text, on the laptop GPU. Replaceable by any local command | Yes |
| PipeWire (`pw-record`, `pw-play`) | Recording from the microphone and playing the voice | Yes |
| espeak-ng | The fallback voice, always available | Yes |
| Piper | Optional, more natural local voice, if installed | Yes |
| Gradium Phonon (`phonon-31m-en` through the `ptts` runtime) | The voice, on the laptop CPU, offline; installed by `tools/setup_phonon.sh` | Yes |
| Ollama with the untouched `qwen3.5:4b` | Only the comparison row in the answer-buttons table; the app does not call it | Yes |
| aiohttp | The hub: web server for the pages, the WebSocket, and the client for the local model server | Yes |
| bleak | Bluetooth LE connection to the glasses | Yes |
| segno | The QR code with the phone URL on the stage page | Yes |
| evdev (optional) | Reading the Bluetooth remote on the laptop directly | Yes |
| Even Realities G1 protocol | The published Bluetooth LE protocol of the stock glasses firmware ([even-realities/EvenDemoApp](https://github.com/even-realities/EvenDemoApp)), used by the `g1` driver to send text to their displays | Yes |
| Glassly G1 custom firmware (G1CFW) protocol | The private command set of Glassly's firmware for the G1 ([tetramo-labs/glassly-g1-cfw](https://github.com/tetramo-labs/glassly-g1-cfw)), used by the `g1cfw` driver to draw text and boxes on the 640 x 200 canvas and to read temple taps and head attitude. Our driver is our own implementation from their protocol notes; no code was copied | Yes |
| Flipper Zero | Its stock Bluetooth remote app, used as a hand-held keyboard with arrows, OK and back | Yes |
| SQLite (Python standard library) | The store of sentences the user has said | Yes |
| Aikido | Security scan of this repository (not run yet) | No |
| pytest, pytest-asyncio, ruff | Tests and linting | No |

The pages load no fonts, scripts or styles from the internet.

## Hardware used

- Framework 16 laptop with a Radeon RX 7700S GPU: runs everything.
- Even Realities G1 glasses: the display in the user's view.
- Flipper Zero: the hand-held selector.
- Android phone: the keyboard, through its browser.

Model speed on this laptop (tuned 2B, CPU only): one request 0.37 s; one round of suggestions (seven
requests at once) 0.66 to 1.46 s. The tuned 4B and the tuned 0.8B answer-buttons model run on the GPU
(llama.cpp Vulkan build). See `models/README.md`.

## Not done yet

- The glasses have not been tried in the running app on a real pair. The `g1cfw` driver (Glassly firmware)
  follows Glassly's protocol notes; the `g1` driver (stock firmware) follows the published Even Realities
  protocol and is untested.
- The Flipper Zero has not been tried on the real device.
- Listening has been checked on recorded speech only, not yet on a live voice in a room.
- The phone page has been checked in a desktop browser only, not yet on the phone.
- The tuned 4B and 0.8B sentence models are not yet served on the laptop; the app uses the tuned 2B.
- The model runs on the laptop, not on the phone itself.
- English only.
- The Aikido scan has not been run yet.

## Related work and what is different here

- Google's SpeakFaster (Cai et al., Nature Communications 2024) and "Context-Aware Abbreviation Expansion
  Using Large Language Models" (Cai et al., NAACL 2022) expand word initials into sentences with large
  language models, using the conversation as context. The 2022 work used a 64-billion-parameter model.
- Reply-suggestion apps such as Lingraphica Conversations, Voixa, Alek and Ryan's Voice suggest replies for
  people who use communication aids.

What is different here: one letter per word, on a model of 4 billion parameters or fewer that runs on the
device with no internet, with what the other person said as context; corrections by tapping one word;
answer buttons for questions with obvious answers; and glasses plus a hand-held remote, so the user can
reply while looking at the other person.

## Licence

Apache-2.0. See [LICENSE](LICENSE).
