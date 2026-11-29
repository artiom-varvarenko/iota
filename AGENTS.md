# AGENTS.md

A guide for any coding or reviewing agent that opens this repository. Humans: the same facts are in
[README.md](README.md); how to check each claim is in [docs/EVALUATION.md](docs/EVALUATION.md).

## What this is

Iota is a communication aid for people who cannot speak. The user types only the first letter of
each word on a phone page; a tuned Qwen3.5-4B on the laptop GPU, given what the other person just said
(transcribed on the laptop), writes the sentence, and the laptop speaks it once the user picks it. A tuned
Qwen3.5-0.8B turns questions into one-tap answer buttons. Even Realities G1 glasses show the options and a
Bluetooth remote picks one. Nothing uses the internet at run time; the models were trained on distil labs.

## Layout

```
oneletter/            the app (one Python process, "the hub")
  __main__.py         python -m oneletter: builds the services from config and starts the hub
  config.py           TOML config over built-in defaults, strict validation
  text.py             letters, matching, the trained input format, the display form
  state.py            the conversation state and a pure reducer (actions in, effects out)
  phrases.py          sentences the user said before (SQLite)
  llm.py              client for llama.cpp's OpenAI-style server, GBNF grammar builder, FakeLLM
  engine.py           suggestions, word alternatives, answer buttons (model or built-in rules)
  hub.py              aiohttp app: pages, WebSocket, pairing, runs the reducer's effects
  net.py              LAN address, pairing token, QR code
  stt.py  tts.py      listening (pw-record + whisper.cpp server) and the voice (Phonon, Piper, espeak-ng)
  remote.py           optional evdev reader for a Bluetooth remote
  glasses/            layout.py and scene.py (pure renderers), sim.py, g1.py (stock firmware),
                      g1cfw.py + cfwproto.py + head.py (Glassly firmware)
  web/                phone.html/js/css, stage.html/js/css, shared.js (no framework, no build step)
models/               the two model contracts, reviewed test sets, platform scores, runtime/ serving scripts
eval/                 evaluation scripts; results/ holds every saved measurement
tools/                hand-run checks for a running hub and for each device (demo_drive.py, *_check.py, say.py)
docs/                 architecture.md, EVALUATION.md, glasses-glassly.md, hardware.md, remote.md
tests/                pytest suite; fakes only, no network, no devices
results.json          every headline number with its unit and source file (written by eval/collect_results.py)
```

## Install, test and run with fakes (under a minute)

Needs Linux, [uv](https://docs.astral.sh/uv/) and Python 3.12 or newer (built on 3.14; the tests also pass
on 3.12). These commands were run from a clean copy of the tracked files:

```bash
uv sync                                                  # aiohttp, bleak, segno + pytest, pytest-asyncio, ruff
uv run pytest -q                                         # the whole suite, about 25 s
uv run ruff check .                                      # lint: "All checks passed!"
uv run python eval/collect_results.py --check            # "results.json matches the sources"
uv run python -m oneletter --fake-llm --no-mic --no-voice --port 8765   # the hub, no model or hardware
```

With the hub running, in a second terminal:

```bash
curl -s http://127.0.0.1:8765/api/health                 # {"ok": true}
uv run python tools/demo_drive.py --port 8765            # plays a conversation over /ws; ends "ALL CHECKS PASSED"
```

Open `http://127.0.0.1:8765/stage` (big screen) and `http://127.0.0.1:8765/` (phone page) in a browser;
`/stage?demo=1` plays a scripted demo. With `--fake-llm` the sentences are nonsense words that fit the
letters: that is the fake model, not the tuned one. With `--fake-llm` and no `[store] path` in the config,
the phrase store is kept in memory, so test runs never write into the user's store
(`~/.local/share/oneletter/phrases.sqlite`); `--store PATH` picks a file.
The real models need llama.cpp and the model files, which are not in the repo (README, setup steps 2-3).

## How the pieces talk

- **Pages and hub:** one WebSocket at `/ws`, JSON text frames. A page sends one action per frame (`key`,
  `word`, `choose`, `correct`, `alt`, `button`, `quick`, `nav`, `heard`, ...); the hub answers with
  `hello` once and then the whole state on every change. Every inbound message is validated by
  `state.reduce`, which raises `ValueError` on a malformed one.
- **Reducer and effects:** `state.reduce(state, action, now)` is pure. It changes the state and returns
  effects (`("suggest",)`, `("buttons", text)`, `("alternatives", s, w)`, `("speak", text, words)`,
  `("listen", on)`); `hub.py` runs them and applies their results with version checks (`set_suggestions`
  and friends), so a stale result never overwrites a newer state.
- **Models:** `llm.LlamaServer` posts OpenAI-style chat requests to llama.cpp on 127.0.0.1 (sentences
  :8083, answer buttons :8082) with a GBNF `grammar` that forces one word per typed token. The system prompt
  is the contract's `task_description`, verbatim (`models/*/job_description.json`).
- **Listening:** `stt.Listener` reads `pw-record`, cuts utterances, and posts each to whisper.cpp's server
  on 127.0.0.1:8085 (falls back to a per-utterance command); the text becomes a `heard` action.
- **Voice:** `tts.Speaker` runs the voice back end as a subprocess (argument lists, no shell) and plays
  the WAV with `pw-play`.
- **Glasses and remote:** `glasses/*` drivers talk Bluetooth LE through `bleak`; taps come back as `nav`
  actions. A Bluetooth keyboard remote reaches the hub as arrow keys in a page (`shared.js bindKeys`) or
  through `remote.py` (evdev).

Details: [docs/architecture.md](docs/architecture.md).

## Where every measured result lives

| What | File |
|---|---|
| All headline numbers, with unit, wording and source | [`results.json`](results.json) (from `eval/collect_results.py`) |
| Platform scores, sentences (untouched vs tuned, teacher, Gemini) | [`models/initials-expand/scores.json`](models/initials-expand/scores.json) |
| Platform scores, answer buttons | [`models/quick-replies/scores.json`](models/quick-replies/scores.json) |
| Sentences on the laptop, greedy (53.0%) | [`eval/results/check_4b-q6k-lora-vulkan_greedy-grammar.json`](eval/results/check_4b-q6k-lora-vulkan_greedy-grammar.json) |
| Sentences through the app's engine (exact@1, exact@3) | [`eval/results/local_score_4b-q6k-lora-vulkan_final.md`](eval/results/local_score_4b-q6k-lora-vulkan_final.md) |
| Key presses saved (simulated user) | [`eval/results/keypress_sim_4b-q6k-lora-vulkan_final.md`](eval/results/keypress_sim_4b-q6k-lora-vulkan_final.md) |
| Answer buttons on the laptop | [`eval/results/buttons_qr-0.8b-tuned-vulkan.md`](eval/results/buttons_qr-0.8b-tuned-vulkan.md), [`buttons_rules.md`](eval/results/buttons_rules.md), [`buttons_qwen3.5-4b.md`](eval/results/buttons_qwen3.5-4b.md) |
| Untouched baselines on the laptop (adapter off per request: no grammar, grammar, grammar + worked examples) and the heard line removed | [`eval/results/sentences_*.md`](eval/results/), [`buttons_qr-0.8b-untouched-vulkan.md`](eval/results/buttons_qr-0.8b-untouched-vulkan.md) |
| Same letters, different question (30 minimal pairs) | [`eval/results/context_pairs_4b-tuned-vulkan.md`](eval/results/context_pairs_4b-tuned-vulkan.md) |
| Looks at the suggestions per sentence (simulation, no model) | [`eval/results/looks_count.md`](eval/results/looks_count.md) |
| Answer buttons: the scale options the app adds to open questions (recount, rows, AI-agent judgements) | [`eval/results/buttons_scale_qr-0.8b-tuned-vulkan.md`](eval/results/buttons_scale_qr-0.8b-tuned-vulkan.md) |
| Own sentences first: the phrase store over a replayed day, with and without the heard-line rule | [`eval/results/phrase_day_saved.md`](eval/results/phrase_day_saved.md) |
| Model request times | [`eval/results/speed_bench_4b-q6k-lora-vulkan.json`](eval/results/speed_bench_4b-q6k-lora-vulkan.json) |
| End-to-end timings through the running hub | [`eval/results/hub_timing_4b-q6k-lora-vulkan_2026-11-29.md`](eval/results/hub_timing_4b-q6k-lora-vulkan_2026-11-29.md) |
| Train/test overlap | [`eval/results/leakage_initials-expand.json`](eval/results/leakage_initials-expand.json), [`leakage_quick-replies.json`](eval/results/leakage_quick-replies.json) |
| Tried on submission day, not in the app: 14 more trainings, the short-answer test (255 rows) and its scores, the B3 adapter (`5c33b67a`) on the laptop | [`models/initials-expand/platform/later_runs.json`](models/initials-expand/platform/later_runs.json), [`models/README.md`](models/README.md), `eval/results/*5c33b67a*`, `eval/results/*_short-v1.*`, `eval/results/film_lines_*` |
| Earlier runs (2B on the CPU, other sampling settings) | the other files in [`eval/results/`](eval/results/), described in [`eval/README.md`](eval/README.md) |

Numbers that are not in a file (the glasses' drawing times from `tools/glasses_cfw_check.py --bench`) are
marked as such in the README and in docs/EVALUATION.md.

## Conventions

- **One module, one job, one test file.** Each module in `oneletter/` has its own test file in `tests/`
  (`text.py` -> `test_text.py`, `engine.py` -> `test_engine.py`, `glasses/g1cfw.py` ->
  `test_g1cfw_driver.py`, ...). Change a module and its tests together.
- **Tests use fakes only.** `FakeLLM`, `FakeListener`, `FakeSpeaker` and the `sim` glasses; no test needs
  the internet or a device. The suite passes in a network namespace with only the loopback device:
  `unshare -rn sh -c 'ip link set lo up && uv run --offline pytest -q'`. Run `uv run pytest -q` and
  `uv run ruff check .` before handing work back; both must stay green.
- **No network at run time.** Only 127.0.0.1 servers, Bluetooth, and the phone on the local network
  (with the pairing token). Pages load no remote fonts, scripts or styles (`tests/test_offline.py`).
- **Security rules.** No `shell=True`, `eval`, `exec`, `pickle` or unsafe YAML; subprocesses get argument
  lists; page text is set with `textContent`, never `innerHTML`; the hub binds to 127.0.0.1 unless `--lan`.
- **Few dependencies.** Run time: `aiohttp`, `bleak`, `segno` (`evdev` optional). Do not add others.
- **The model contracts are fixed.** Changing a `task_description` voids every score.
- **Only measured numbers.** A number in the docs must come from a file under `models/` or
  `eval/results/`; after changing a result file, run `uv run python eval/collect_results.py`.
- Python: `from __future__ import annotations`, type hints, standard-library `logging`, no prints in
  library code. The app name ("Iota") is the constant `APP_NAME` in `oneletter/__init__.py`; the package keeps
  the working title's name, `oneletter`: do not rename it.
