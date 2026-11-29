# How to check this project in ten minutes

The distil labs track scores three things: **lift** (the untouched base model against the tuned one on the
project's own test set, 40%), **usefulness** in a real application (30%) and **creativity** (30%). This page
takes them one at a time: the claim in one sentence, the files that hold the evidence, and a command that
reproduces or inspects it, with the output to expect.

Every number on this page is also in [`results.json`](../results.json), with its unit, its wording and the
file it was read from. That file is written by [`eval/collect_results.py`](../eval/collect_results.py), and
[`tests/test_results_json.py`](../tests/test_results_json.py) fails when it and the source files disagree.

Start here (no model server, no GPU, no hardware; about a minute):

```bash
uv sync
uv run python eval/collect_results.py --check   # -> results.json matches the sources
uv run pytest -q                                # -> all tests pass, no network, no devices
```

The scripts that measured the models on the laptop need the model servers on the GPU (setup steps 2 and 3 in
the [README](../README.md#setup)); their saved output is in [`eval/results/`](../eval/results/).

## 1. Lift

**Claim.** Tuning lifts the sentence model, Qwen3.5-4B, from **6.6%** to **51.5%** exact sentences on the
first guess (**44.9 points**), and the answer-buttons model, Qwen3.5-0.8B, from **21.4%** to **94.8%** exact
answers (**73.4 points**), on reviewed test sets of 198 and 346 rows; on this laptop the tuned models score
**53.0%** and **94.5%** on the same rows.

### The two tasks and their contracts

| Model | Contract (system prompt, verbatim) | Input | Output | Metric |
|---|---|---|---|---|
| Sentences | [`models/initials-expand/job_description.json`](../models/initials-expand/job_description.json) | `Heard: <what the other person said, or (nothing)>`<br>`Typed: <one token per word>` | the sentence, lower case, no punctuation except apostrophes | exact sentence on the first guess |
| Answer buttons | [`models/quick-replies/job_description.json`](../models/quick-replies/job_description.json) | `Heard: <what the other person said>` | `{"kind": "yes_no" \| "choice" \| "open", "options": [...]}` | exact JSON: the kind and every option |

The app sends the contract's `task_description` as the system prompt, unchanged, and builds the user message
with the same function the training rows follow (`oneletter/text.py`, `user_message`).

### The reviewed test sets

- [`models/initials-expand/test.jsonl`](../models/initials-expand/test.jsonl): 198 rows. 279 rows were
  generated; every one was read by hand and 81 were dropped as padded, ungrammatical or impossible to guess.
  137 rows have something heard, 61 start with nothing heard; 149 are letters only, 49 have one or two
  words typed in full.
- [`models/quick-replies/test.jsonl`](../models/quick-replies/test.jsonl): 346 rows (138 yes/no, 112
  choice, 96 open), read by hand.

```bash
uv run pytest -q tests/test_test_sets.py
# -> 3 passed: 198 and 346 rows; every Typed line fits its sentence; every answer has a known kind
```

### Scores on the distil labs platform (28 November 2026)

Sources: [`models/initials-expand/scores.json`](../models/initials-expand/scores.json) and
[`models/quick-replies/scores.json`](../models/quick-replies/scores.json).

| Sentences (198 rows) | Untouched | Tuned |
|---|---|---|
| Qwen3.5-0.8B | 0.0% | 38.9% |
| Qwen3.5-2B | 2.0% | 44.4% |
| **Qwen3.5-4B (the app's model)** | **6.6%** | **51.5%** |
| Teacher, zai.glm-5.3-low-thinking | | 44.9% and 42.9% (two runs) |
| Gemini 3.8 Flash | | 52.0% |

| Answer buttons (346 rows) | Untouched | Tuned |
|---|---|---|
| **Qwen3.5-0.8B, 3 epochs (the app's model)** | **21.4%** | **94.8%** |
| Qwen3.5-0.8B, 5 epochs | 22.0% | 94.5% |
| Qwen3.5-2B, 3 epochs | 35.0% | 94.2% |
| Teacher, zai.glm-5.3-low-thinking | | 92.5% (two runs) |
| Gemini 3.8 Flash | | 90.2% |

All students were trained on 19,907 rows (sentences, 5 epochs) or 4,000 rows (answer buttons). The tuned
4B is level with Gemini 3.8 Flash and above the teacher that wrote its training data; all three tuned
answer-button students are above both.

```bash
python3 -c "import json; [print(s['model'], s['untouched'], '->', s['tuned']) for s in json.load(open('models/initials-expand/scores.json'))['students']]"
# -> Qwen3.5-0.8B 0.0 -> 38.9
#    Qwen3.5-2B 2.0 -> 44.4
#    Qwen3.5-4B 6.6 -> 51.5
```

### Scores on this laptop

The same test rows, the tuned models served by llama.cpp's Vulkan build on the laptop GPU (Radeon RX 7700S).

| Measured on the laptop | Score | Source |
|---|---|---|
| Sentences, tuned 4B (Q6_K base + LoRA), greedy, with the app's grammar | **53.0%** (105 of 198) | [`eval/results/check_4b-q6k-lora-vulkan_greedy-grammar.json`](../eval/results/check_4b-q6k-lora-vulkan_greedy-grammar.json) |
| The platform's own predictions for the tuned 4B, scored by the same script | 51.5% (102 of 198) | same file, `platform` field of each row |
| Sentences, tuned 4B through the app's suggestion engine: first suggestion / any of the three | 51.0% / **62.1%** | [`eval/results/local_score_4b-q6k-lora-vulkan_final.md`](../eval/results/local_score_4b-q6k-lora-vulkan_final.md) |
| Answer buttons, tuned 0.8B (Q8_0 base + LoRA), model alone | **94.5%** (327 of 346) | [`eval/results/buttons_qr-0.8b-tuned-vulkan.md`](../eval/results/buttons_qr-0.8b-tuned-vulkan.md) |
| Answer buttons, the same with the built-in rules for its 2 unusable answers (what the app does) | 94.8% (328 of 346) | same file |
| Answer buttons, untouched qwen3.5:4b (a larger base model, served by Ollama), model alone | 82.1% (284 of 346) | [`eval/results/buttons_qwen3.5-4b.md`](../eval/results/buttons_qwen3.5-4b.md) |
| Answer buttons, the built-in rules alone (no model) | 83.2% (288 of 346) | [`eval/results/buttons_rules.md`](../eval/results/buttons_rules.md) |

The untouched base models were not run on the laptop; their scores are the platform's. The laptop numbers
can be recounted from the saved answers without any model:

```bash
uv run pytest -q tests/test_results_json.py
# -> 8 passed: results.json equals what the source files say; 105 of 198 recounted from the saved rows;
#    327 and 328 of 346 recounted from the saved raw answers with the app's own parser; the rules file
#    matches the rules in the code
uv run python eval/buttons_score.py
# -> | built-in rules | 97.4% | 83.2% | 99.3% | 50.0% | 99.0% | 0 |   (rewrites eval/results/buttons_rules.*)
```

With the model servers running (see the README), the laptop runs are:

```bash
python3 models/runtime/check.py --url http://127.0.0.1:8083/v1 --rows 198 --grammar --json out.json
# -> "exact_vs_reference": 105 in the saved run; a rerun can differ by a few rows, because the local
#    server does not give the same sentence every time (see models/README.md)
uv run python eval/buttons_score.py --base-url http://127.0.0.1:8082/v1 --model quick-replies --label check
uv run python eval/local_score.py --base-url http://127.0.0.1:8083/v1 --concurrency 1 --sampling greedy+n --fill
```

### Why the typed letters are computed by code

The teacher model wrote the sentences, but large models often miscount words or get a first letter wrong
when asked for the initials too. [`models/initials-expand/fix_rows.py`](../models/initials-expand/fix_rows.py)
throws the teacher's `Typed:` line away and computes it from the sentence: the first letter of every word,
and in some rows of four or more words one or two content words typed in full. So no training or test row
has letters that disagree with its sentence (`tests/test_test_sets.py` checks every test row), and the app
reads what the user types with the same rules (`oneletter/text.py`).

### How leakage between training and test data is prevented

- `fix_rows.py train ... --exclude <test file>` drops every training row whose answer is a test answer, and
  every repeated (Heard, answer) pair.
- [`eval/leakage_check.py`](../eval/leakage_check.py) compares the training uploads with the test sets.
  Results: [`eval/results/leakage_initials-expand.json`](../eval/results/leakage_initials-expand.json) and
  [`eval/results/leakage_quick-replies.json`](../eval/results/leakage_quick-replies.json).

| | Sentences (198 test rows, 19,907 training rows) | Answer buttons (346 test rows, 4,000 training rows) |
|---|---|---|
| Test answer also a training answer | 0 | 288 (expected: most answers are the same few JSON objects, such as yes/no or open) |
| Test input also a training input | 6, each with a different answer in training (listed in the file) | 0 (no Heard line is shared) |
| Test input and answer both in training | 0 | 0 |

The training files are not in this repo; the result files keep their row counts and SHA-256 hashes so a
published copy can be matched to them. The test rows were written by the same teacher as the training rows,
so they come from the same distribution; a test set written by people would be harder.

## 2. Usefulness

**Claim.** A person who cannot speak answers with one key per word, or with no key at all, and a careful
user needs **58.2%** fewer key presses than typing in full, with everything running on the laptop and no
internet.

### The design rules (from the author; the code keeps them)

1. **Answer without typing when possible.** When the other person stops speaking, answer buttons appear:
   Yes / No, or the choices they offered.
2. **One letter per word** for everything else. A longer token is a whole word typed in full.
3. **Nothing is spoken until the user chooses it.** One action says "Sorry, that is not what I meant."
4. **Hold the turn:** one action says "One moment, please."
5. **The user's own sentences come first**, except after a heard line the model's guess does not share: then
   the model's best guess is first and the sentence said before is second, so a drink is not ordered again
   when the bill is asked (`uv run pytest -q tests/test_engine.py -k said_before` -> 3 passed).
6. **A wrong guess is fixed by tapping the wrong word**, choosing another word with the same first letter,
   and letting the rest re-form.
7. **Three suggestions, in fixed places.**

More detail: [`docs/architecture.md`](architecture.md).

### Key presses saved

[`eval/keypress_sim.py`](../eval/keypress_sim.py) plays a careful user on all 198 rows against the tuned 4B
with the app's settings: type the letters, take the exact sentence if it is among the three, otherwise tap
the first wrong word and pick the right one (or type that word in full), and repeat. Source:
[`eval/results/keypress_sim_4b-q6k-lora-vulkan_final.md`](../eval/results/keypress_sim_4b-q6k-lora-vulkan_final.md).

| | Value |
|---|---|
| Key presses and taps per sentence | 11.0 |
| Characters to type the same sentences in full | 26.2 |
| Saved | **58.2%** (61.2% when the other person spoke first) |
| Right at first look / fixed by taps / typed in full | 61.6% / 38.4% / 0.0% |

The phrase store is empty in this simulation, so the user's own earlier sentences never help: the numbers
measure the model and the engine alone. A dry run of the simulator without a model:
`uv run python eval/keypress_sim.py --fake --limit 10` (writes `eval/results/keypress_sim_fake.*`, which git
ignores).

### Measured delays

| Step | Median | Source |
|---|---|---|
| One round of suggestions as the app asks (a greedy request plus one request with `"n": 6`), 24 rounds | 0.611 s | [`eval/results/speed_bench_4b-q6k-lora-vulkan.json`](../eval/results/speed_bench_4b-q6k-lora-vulkan.json), `greedy+n6` |
| The same round as seven separate requests (the old way) | 1.206 s | same file, `separate` |
| Word alternatives, one request with `"n": 8` | 0.663 s | same file, `alt-n8` |
| Answer buttons, one request, over the 346 rows | 0.144 s | [`eval/results/buttons_qr-0.8b-tuned-vulkan.json`](../eval/results/buttons_qr-0.8b-tuned-vulkan.json), `median_seconds` |

Other programs shared the GPU during these runs. The end-to-end times through the running hub in the
README's speed table (for example 628 ms median from the last key to the suggestions) come from
`uv run python tools/demo_drive.py --port 8765 --timing 10`; that printout was not saved as a file, so
treat them as reported, not as checkable here. The glasses' own drawing times are in
[`docs/glasses-glassly.md`](glasses-glassly.md) and were printed by `tools/glasses_cfw_check.py --bench`.

### What runs offline, and on which hardware

| Device | What runs on it |
|---|---|
| Framework 16 laptop, Radeon RX 7700S GPU (8 GB) | Tuned 4B sentences (port 8083) and tuned 0.8B answer buttons (port 8082) in llama.cpp's Vulkan build, 5.3 GB of graphics memory together; Whisper small.en in whisper.cpp (port 8085) |
| The same laptop, CPU | The hub (Python, aiohttp), the voice (Gradium Phonon, or espeak-ng), the phrase store (SQLite) |
| Phone | Only a web page served by the laptop: keyboard, suggestions, tap-to-correct, answer buttons |
| Even Realities G1 glasses on Glassly's firmware | The display in the user's view and temple taps, over Bluetooth LE |
| Flipper Zero | Its stock Bluetooth remote app, as a hand-held keyboard (arrows, OK, back) |

Every server address is on 127.0.0.1 and the pages load nothing from the internet:

```bash
uv run pytest -q tests/test_offline.py
# -> 2 passed
```

A LAN client (the phone) needs the pairing token the hub prints; the laptop itself needs none
(`uv run pytest -q tests/test_hub.py -k "token or lan"`).

### The glasses and the remote

- **Glasses.** The `g1cfw` driver draws text and boxes on the 640 x 200 canvas of Glassly's firmware and
  reads temple taps (right single tap = say the highlighted option, left single tap = next option, double =
  back, triple = next row). The running app drove both arms of the real pair and the firmware acknowledged
  every scene; nobody has yet looked at the lens while the app drew on it. See
  [`docs/glasses-glassly.md`](glasses-glassly.md).
- **Remote.** Both pages turn arrow keys, Enter/Space and Backspace/Escape into navigation, so a Bluetooth
  keyboard remote works with no extra software; the Flipper Zero itself has not been tried. See
  [`docs/remote.md`](remote.md).

## 3. Creativity

**Claim.** Unlike the related work we know of, One Letter expands one letter per word into a sentence with
a model of 4 billion parameters or fewer, on the device and with no internet, uses what the other person
just said as context, and puts the options in the user's view on glasses.

- **Related work.** Google's SpeakFaster (Cai et al., Nature Communications 2024) and "Context-Aware
  Abbreviation Expansion Using Large Language Models" (Cai et al., NAACL 2022) expand word initials into
  sentences using the conversation as context; the 2022 work used a 64-billion-parameter model. Reply
  suggestion apps such as Lingraphica Conversations, Voixa, Alek and Ryan's Voice suggest whole replies.
- **What is new here.** One letter per word on a 4B model that runs on a laptop GPU with no internet; the
  heard sentence as context in the trained input; a second tiny model (0.8B) that turns a question into
  one-tap answer buttons; a grammar that forces one word per typed letter, so every suggestion fits what
  was typed; tap-to-fix one word while the rest re-forms; glasses plus a hand-held remote, so the user can
  answer while looking at the other person.
- **Honest about the limits.** Even the large cloud model gets the exact sentence on the first guess only
  about half the time on this test set (Gemini 3.8 Flash 52.0%, the tuned 4B 51.5%). The app is built
  around that: three suggestions instead of one (the right sentence is among them 62.1% of the time on the
  laptop), a tap on a wrong word to fix it, and the user's own earlier sentences ranked high. Exact match
  is a strict score: many sentences fit the same letters, and some test sentences cannot be guessed from
  the letters at all.

## What is not done

- The untouched base models were scored on the platform only, not on the laptop.
- No test set written by people; the test rows come from the same teacher as the training rows.
- The training files are not published in this repo (their hashes are in the leakage results).
- The glasses were not looked at while worn in the app, and the Flipper Zero was not tried on the real
  device.
- Listening was checked on synthetic speech clips only; the time from the end of speech to the answer
  buttons was not measured with a microphone.
- The hub's end-to-end timings were not saved as result files.
- The model runs on the laptop, not on the phone itself. English only.
