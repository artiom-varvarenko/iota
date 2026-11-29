# How to check this project in ten minutes

The distil labs track scores three things: **lift** (the untouched base model against the tuned one on the
project's own test set, 40%), **usefulness** in a real application (30%) and **creativity** (30%). This page
takes them one at a time: the claim in one sentence, the files that hold the evidence, and a command that
reproduces or inspects it, with the output to expect.

Every number on this page that names a source file is also in [`results.json`](../results.json), with its
unit, its wording and the file it was read from. The few numbers that were only printed and never saved
(the hub's end-to-end timings, the glasses' drawing times) are marked as reported, not checkable. That file is written by [`eval/collect_results.py`](../eval/collect_results.py), and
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

**Claim.** On the platform, tuning lifts the sentence model, Qwen3.5-4B, from **6.6%** to **51.5%** exact
sentences on the first guess (**44.9 points**), and the answer-buttons model, Qwen3.5-0.8B, from **21.4%** to
**94.8%** exact answers (**73.4 points**), on reviewed test sets of 198 and 346 rows. On this laptop the app's
first suggestion is exact in **51.0%** of the rows (the greedy check script: **53.0%**), and the tuned 0.8B
scores **94.5%** alone and 94.8% with the rules for its unusable answers.

**What the lift does and does not show.** Those are the platform's definition of lift: the untouched model,
asked in the plain trained format, against the tuned one.

- The untouched scores are the platform's own, exported unchanged with their job ids in
  [`models/initials-expand/platform/metrics.json`](../models/initials-expand/platform/metrics.json) and
  [`models/quick-replies/platform/metrics.json`](../models/quick-replies/platform/metrics.json) (13 of 198
  and 74 of 346 rows). The platform publishes the per-row answers of tuned models and evaluations, but not of
  the untouched models, so these two numbers cannot be recounted row by row.
- The untouched 4B was scored there without the app's grammar, which forces one word per typed letter. On the
  laptop it was also run with the grammar, and with worked examples on top: **12.1%** and **17.2%**, so the
  tuned 4B is 40.9 and 35.9 points above them (the three untouched baselines are below).
- For answer buttons the practical comparison is the app without the tuned model: the built-in rules alone
  score 83.2% (optimistic, see below) and an untouched qwen3.5:4b in JSON mode 82.1%. The tuned 0.8B adds
  **11.6 points** over the rules (328 against 288 of 346 rows).
- 72 of the 198 sentence test answers are within one word of a training answer (see the leakage section).
  Without them the greedy laptop score is 45.2% (57 of 126).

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
4B is one row of 198 below Gemini 3.8 Flash (102 against 103) and above the teacher that wrote its training data; all three tuned
answer-button students are above both.

```bash
python3 -c "import json; [print(s['model'], s['untouched'], '->', s['tuned']) for s in json.load(open('models/initials-expand/scores.json'))['students']]"
# -> Qwen3.5-0.8B 0.0 -> 38.9
#    Qwen3.5-2B 2.0 -> 44.4
#    Qwen3.5-4B 6.6 -> 51.5
```

**Tried on submission day, not in the app.** Fourteen more trainings (table, ids and the data counts in
[`models/README.md`](../models/README.md#what-we-tried-after-round-1-29-nov-2026-none-of-it-is-in-the-app);
the platform's export in
[`models/initials-expand/platform/later_runs.json`](../models/initials-expand/platform/later_runs.json)).

- **Lift, step by step, on the same 198 rows.** On the platform: untouched 4B 6.6% (the same base model scored
  4.5% to 8.1% in the later jobs: the untouched score moves by a few rows between runs); tuned, round 1 (the
  app's model) 51.5%; tuned with more data, one epoch on 47,190 rows (B3, not in the app) 58.1%. On this
  laptop, with the app's grammar: untouched 12.1%, untouched plus four worked examples 17.2%, round 1 tuned
  53.0%, B3 56.6%. Data moved the score (two epochs: 51.5% on 28,144 rows, 55.6% on 32,873 rows, 56.1% on
  47,190 rows); the learning rate, the LoRA rank, the batch size and another
  4B student did not (49.0% to 52.5% against the control's 51.0%; Qwen3-4B-Instruct-2507 47.5%). On the same
  rows the teacher scored 44.9% and 42.9% and Gemini 3.8 Flash 52.0%.
- **The short-answer test** (255 rows, `models/initials-expand/test_short_v1.jsonl`, generated with the same
  settings as the short-answer training rows, read by hand, no answer shared with training; part of a gain
  on it is the model learning that style): untouched 4B 5.1%, teacher 46.7% (both runs), Gemini 3.8 Flash
  61.2%, the app's model 41.2% (hosted on the platform at temperature 0; 41.6% on the laptop, greedy with the
  app's grammar), round 2's 4B (S2.1) 69.0%, B3 67.8% (laptop 67.5%).
- **Why the app keeps round 1's model.** B3 is better on both tests here too (laptop, greedy with the app's
  grammar: 56.6% against 53.0% on the 198 rows,
  [`eval/results/sentences_4b-5c33b67a-vulkan_app-grammar.md`](../eval/results/sentences_4b-5c33b67a-vulkan_app-grammar.md)),
  but through the app's engine it changed three lines of the demo conversation, five runs of five
  ([`eval/results/film_lines_4b-5c33b67a_idle.md`](../eval/results/film_lines_4b-5c33b67a_idle.md); round 1's
  model passes all: [`film_lines_4b-6c3bc265_idle.md`](../eval/results/film_lines_4b-6c3bc265_idle.md)). Every
  other number in this guide is round 1's model.

### Scores on this laptop

The same test rows, the tuned models served by llama.cpp's Vulkan build on the laptop GPU (Radeon RX 7700S).

| Measured on the laptop | Score | Source |
|---|---|---|
| Sentences, tuned 4B (Q6_K base + LoRA), greedy check script (`models/runtime/check.py`), with the app's grammar | **53.0%** (105 of 198) | [`eval/results/check_4b-q6k-lora-vulkan_greedy-grammar.json`](../eval/results/check_4b-q6k-lora-vulkan_greedy-grammar.json) |
| The platform's own predictions for the tuned 4B, scored by the same script | 51.5% (102 of 198) | same file, `platform` field of each row |
| Sentences, tuned 4B through the app's suggestion engine: first suggestion / among those shown (up to three) | **51.0%** / **62.1%** | [`eval/results/local_score_4b-q6k-lora-vulkan_final.md`](../eval/results/local_score_4b-q6k-lora-vulkan_final.md) |
| The same three scores without the 72 rows that are within one word of a training answer: greedy / platform / app, among those shown | 45.2% (57 of 126) / 42.1% (53 of 126) / 51.6% (65 of 126) | [`eval/results/leakage_initials-expand.json`](../eval/results/leakage_initials-expand.json), `scores_without_near_answers` |
| Answer buttons, tuned 0.8B (Q8_0 base + LoRA), model alone | **94.5%** (327 of 346) | [`eval/results/buttons_qr-0.8b-tuned-vulkan.md`](../eval/results/buttons_qr-0.8b-tuned-vulkan.md) |
| Answer buttons, the same with the built-in rules for its 2 unusable answers (what the app does) | 94.8% (328 of 346) | same file |
| Answer buttons, untouched qwen3.5:4b (a larger base model, served by Ollama), model alone | 82.1% (284 of 346) | [`eval/results/buttons_qwen3.5-4b.md`](../eval/results/buttons_qwen3.5-4b.md) |
| Answer buttons, the built-in rules alone (no model) | 83.2% (288 of 346) | [`eval/results/buttons_rules.md`](../eval/results/buttons_rules.md) |
| What the tuned 0.8B adds over the rules alone (the app's fallback) | +11.6 points (40 of 346 rows) | the two files above |
| The tuned 0.8B recounted from its saved answers with the current code: alone / with the rules | 327 / 328 of 346 (unchanged) | [`eval/results/buttons_scale_qr-0.8b-tuned-vulkan.md`](../eval/results/buttons_scale_qr-0.8b-tuned-vulkan.md) |
| Rows labelled open where the app now adds scale options from rules | 10 of 96 (none of the 250 other rows) | same file |
| Those 10, judged by an AI coding agent (not scored): helpful / harmless / wrong | 7 / 1 / 2 | same file |

**What the buttons score covers, and what the app adds on top.** Every answer-buttons score above is the
model's contract: the kind (`yes_no`, `choice`, `open`) and every option. Since the five-way answer pad the
app adds options from rules (kind `scale`, `oneletter/engine.py` `scale_buttons`) when the model, or the rules
standing in for it, says `open` to a question about an amount, a time or a feeling. They run after the model
and only on `open`, so the model's score cannot change, and the recount confirms it.
[`eval/buttons_scale_check.py`](../eval/buttons_scale_check.py) applies the app's whole path to the saved
answers: the scale rules fire on 10 of the 96 rows labelled open, on no row labelled yes/no or choice, and on
the same 10 rows with no model at all. What the app shows therefore equals the label in 318 of 346 rows. Of
the other 28, 18 are the model's own misses (346 − 328), and in 10 the model was right that the question is
open but the app offers options where the label has none. The test set has no labels for those,
so each was judged by reading it (by an AI coding agent; the verdicts and reasons are in
[`eval/buttons_scale_judgements.json`](../eval/buttons_scale_judgements.json)): 7 helpful (how are you feeling,
how was your weekend, when to run the bath or order the main, when to head out), 1 harmless (how the weather
looks), 2 wrong ("good / okay / great" for "how is the pain today compared to yesterday", "now / later" for
"what time does this bus reach the airport"). Two open questions get no options although the lists would fit;
one of them is a disfluent "How, uh, how are you feeling", where the rules stop at the first "how".
`tests/test_buttons_scale_check.py` fails when the result file and the code disagree.

The greedy check script and the app differ: the script sends one greedy request per row; the app ranks the
greedy answer and six samples by how often each came back. Row by row, 4 rows were right with the greedy
script and not in the app's first place, none the other way round, and in 3 of the 4 the right sentence was
the app's second. The engine's ranking (`oneletter/engine.py`, `_rank`) was not changed, because a change
could not be measured tonight.

### Three untouched baselines on the laptop, and what each proves

The servers the app uses switch the tuned adapter off for a single request (llama.cpp's per-request
`"lora": [{"id": 0, "scale": 0}]`), so the untouched model runs with the same base file, chat template,
system prompt and decoding as the tuned one, and only the adapter differs. Three rows were checked first: the
untouched answers differ from the tuned ones ("my favorite song and jazz" against the tuned "mostly folk songs
and jazz" for `m f s a j`), and over the whole run they differ in 172 of the 198 rows (182 without the grammar,
161 with the examples; the untouched 0.8B's raw answers differ from the tuned 0.8B's in 265 of 346). Greedy,
thinking off, one request at a time, at most 40 tokens per answer (the app allows 84), all 198 rows, per-row
answers saved:

| Untouched 4B on the laptop | Exact | Proves | Source |
|---|---|---|---|
| Contract prompt, no grammar | 6.6% (13 of 198) | the same count as the platform's untouched score (also 13 of 198; the platform's rows are not published, so only the count can be compared) | [`sentences_4b-untouched-vulkan_no-grammar.md`](../eval/results/sentences_4b-untouched-vulkan_no-grammar.md) |
| With the app's grammar | **12.1%** (24 of 198) | the grammar alone is worth 5.6 points (11 rows); 16 answers are run-on text with fewer words than letters typed and count as wrong | [`sentences_4b-untouched-vulkan_app-grammar.md`](../eval/results/sentences_4b-untouched-vulkan_app-grammar.md) |
| With the grammar and four worked examples from the training file in the prompt | **17.2%** (34 of 198) | the stronger baseline a sceptic asks for: prompting closes 5.1 of the 40.9 points (about an eighth) | [`sentences_4b-untouched-vulkan_app-grammar_fewshot4.md`](../eval/results/sentences_4b-untouched-vulkan_app-grammar_fewshot4.md) |
| The same with a second set of four examples | 13.6% (27 of 198) | the few-shot score depends on the examples; the better set is the one quoted | [`..._fewshot4-set2.md`](../eval/results/sentences_4b-untouched-vulkan_app-grammar_fewshot4-set2.md) |
| Tuned 4B, the same script | 53.0% (105 of 198) | 40.9 points over the untouched model with the grammar, 35.9 over the few-shot one; all 198 answers are the same as in the earlier saved check run (`check_4b-q6k-lora-vulkan_greedy-grammar.json`) | [`sentences_4b-tuned-vulkan_app-grammar.md`](../eval/results/sentences_4b-tuned-vulkan_app-grammar.md) |

The worked examples are rows of the training file in the training format (earlier user and assistant turns),
chosen by a fixed rule written in [`eval/fewshot_initials-expand.json`](../eval/fewshot_initials-expand.json):
the first training row of each of four kinds (a question heard with five to seven letters, nothing heard, one
whole word typed, a short answer), none whose first word is "i", none within one word of a test answer or input.
The contract's system prompt already holds two examples of its own. For the answer buttons, the untouched
0.8B run the same way scores 23.4% exact alone (81 of 346; the platform: 21.4%) and 41.9% with the rules for
its 68 unusable answers ([`buttons_qr-0.8b-untouched-vulkan.md`](../eval/results/buttons_qr-0.8b-untouched-vulkan.md)).

```bash
uv run python eval/sentence_baselines.py --lora-scale 0 --no-grammar --label 4b-untouched-vulkan_no-grammar
uv run python eval/sentence_baselines.py --lora-scale 0 --label 4b-untouched-vulkan_app-grammar
uv run python eval/sentence_baselines.py --lora-scale 0 --few-shot eval/fewshot_initials-expand.json \
  --label 4b-untouched-vulkan_app-grammar_fewshot4
uv run python eval/sentence_baselines.py --label 4b-tuned-vulkan_app-grammar
uv run python eval/buttons_score.py --base-url http://127.0.0.1:8082/v1 --model quick-replies \
  --lora-scale 0 --label qr-0.8b-untouched-vulkan
```

Not measured: the untouched model through the app's suggestion engine (three suggestions, corrections).

The tuned, teacher and Gemini scores of the platform can be recounted from the
platform's per-row predictions in `models/*/platform/predictions_*.jsonl`, and the laptop numbers from the
saved answers, without any model:

```bash
uv run pytest -q tests/test_results_json.py tests/test_model_scores.py
# -> results.json equals what the source files say; 105 of 198 recounted from the saved rows; 327 and 328
#    of 346 recounted from the saved raw answers with the app's own parser; the rules file matches the rules
#    in the code; scores.json equals the platform exports; every tuned, teacher and Gemini score and the
#    by-situation splits of the tuned 4B and 2B recount from the platform's per-row predictions
uv run python eval/buttons_score.py
# -> | built-in rules | 97.4% | 83.2% | 99.3% | 50.0% | 99.0% | 0 |   (rewrites eval/results/buttons_rules.*)
uv run python eval/buttons_scale_check.py
# -> 327 and 328 of 346; scale options on 10 of 96 open rows; 7 helpful, 1 harmless, 2 wrong
uv run python eval/phrase_day.py
# -> the phrase-store replay table below (rewrites eval/results/phrase_day_saved.*)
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
| Test answer within one word (replaced, added or dropped) of a training answer | 72 | 307 (expected, as above) |
| ... of those, with the same Typed line in training | 15 | |
| Test input within one word of a training input | 38 | 56 |

Exact strings miss near copies, such as "could you help me get up" in test against "can you help me get up"
in training, so the check also counts answers one word apart. One word is a loose bar for short sentences
("good morning" and "this morning" count), so 72 is an upper bound of the real copies. Recounted without the
72 rows (`scores_without_near_answers` in the result file), the tuned 4B gets 45.2% greedy on the laptop
(57 of 126), 42.1% in the platform's predictions (53 of 126) and 51.6% among the app's suggestions (65 of
126); on the 72 near rows the greedy score is 66.7% (48 of 72). Without only the 15 rows under the same Typed
line, the greedy score stays 53.0% (97 of 183). So part of the headline score comes from sentences close to
ones the model was trained on.

The training files are not in this repo; the result files keep their row counts and SHA-256 hashes so a
published copy can be matched to them. Where the rows came from, with every count, is in
[`models/initials-expand/data_provenance.json`](../models/initials-expand/data_provenance.json). The test rows
were written by the same teacher as the training rows, so they come from the same distribution; a test set
written by people would be harder, and there is none yet.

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
   when the bill is asked (`uv run pytest -q tests/test_engine.py -k said_before` -> 3 passed). Measured
   in [Own sentences first](#own-sentences-first-measured) below.
6. **A wrong guess is fixed by tapping the wrong word**, choosing another word with the same first letter,
   and letting the rest re-form.
7. **Up to three suggestions, in fixed places** (fewer when the samples agree: one in 96 of the 198 test rows).

More detail: [`docs/architecture.md`](architecture.md).

### Key presses saved

[`eval/keypress_sim.py`](../eval/keypress_sim.py) plays a careful user on all 198 rows against the tuned 4B
with the app's settings: type the letters, take the exact sentence if it is among the suggestions, otherwise
tap the first wrong word and pick the right one (or type that word in full), and repeat. Source:
[`eval/results/keypress_sim_4b-q6k-lora-vulkan_final.md`](../eval/results/keypress_sim_4b-q6k-lora-vulkan_final.md).

| | Value |
|---|---|
| Key presses and taps per sentence | 11.0 |
| Characters to type the same sentences in full | 26.2 |
| Saved | **58.2%** (61.2% when the other person spoke first) |
| Right at first look / fixed by taps only / fixed with a word typed in full / typed in full | 61.6% / 17.7% / 20.7% / 0.0% |
| The same sentences on a word-completion keyboard (three suggestions, no model): presses per sentence / saved | 11.1 / 57.6% |
| Presses when the other person spoke first: tuned 4B / word completion | 9.9 / 10.8 |
| Presses when the user starts (nothing heard): tuned 4B / word completion | 13.4 / 11.9 |

Typing in full is a weak baseline, so [`eval/wordcomplete_baseline.py`](../eval/wordcomplete_baseline.py)
adds the keyboard most users already have: after every letter it offers the three words that most often
followed the previous word in the training answers (no model, no heard sentence;
[`eval/results/wordcomplete_baseline.md`](../eval/results/wordcomplete_baseline.md)). Built from the same
in-domain sentences, it does about as well overall (11.1 against 11.0 presses). The tuned model is ahead when
the other person spoke first and behind when the user starts. The simulation is a careful user who always
spots the first wrong word; real users were not measured.

**Type blind, look once.** Presses are not the only cost: with word completion the user must look at the
suggestion bar at least once per word, while with One Letter the letters can be typed without looking, then
one look, plus one per correction. [`eval/looks_count.py`](../eval/looks_count.py) counts both from the same
saved rows, with no model ([`eval/results/looks_count.md`](../eval/results/looks_count.md)): **1.59** looks per
sentence with One Letter (2.18 counting two per correction) against at least **5.65** with word completion
(1.45 against 5.53 when the other person spoke first, 1.90 against 5.90 when the user starts); fewer looks in
189 of the 198 sentences. It is a simulation, and the word-completion count is a lower bound in its favour.

The phrase store is empty in this simulation, so the user's own earlier sentences never help: the numbers
measure the model and the engine alone. A dry run of the simulator without a model:
`uv run python eval/keypress_sim.py --fake --limit 10` (writes `eval/results/keypress_sim_fake.*`, which git
ignores).

### Own sentences first, measured

[`eval/phrase_day.py`](../eval/phrase_day.py) replays the test rows with a real phrase store filling up and
the engine's own `_compose`, once as the app has it and once without the heard-line rule (the said-before
sentence always first). No model: the candidates are the saved suggestions of the app-path run and, for the
minimal pairs, the saved greedy answers. Source:
[`eval/results/phrase_day_saved.md`](../eval/results/phrase_day_saved.md).

| Replay | Turns with a said-before sentence that fits | Said-before first, with the rule (right / wrong) | Without the rule: said-before first and wrong | First right: with / without the rule |
|---|---|---|---|---|
| One day: the 198 rows in order, each sentence stored after its turn | 1 of 198 | 1 (0 / 1) | 1 | 0 / 0 |
| The next day: the same 198 turns, the store holding the first day | 198 of 198 | 155 (153 / 2) | 2 | 153 / 196 |
| Same letters, another question: 30 pairs, both orders, the other side's sentence stored | 60 of 60 | 3 (0 / 3) | 60 | 26 / 0 |

- **One day** of the test set barely touches the store: its 198 sentences are all different, and only one
  turn fits a sentence said earlier ("could you turn me over" after "can you turn me over", with nothing
  heard, so the rule does not apply and the stored one is first and wrong; the model's own first guess was
  that same sentence, and the wanted one is second either way).
- **After another question** the rule does its job: without it, the sentence said before is first and wrong
  in all 60 turns; with it, in 3 (the model itself wrote the other side's sentence), and the model's own first
  guess is right in 26, as in the pairs check.
- **The next day** is the store's best case. It brings the wanted sentence into the three shown in 75 turns
  where the model had not shown it (198 of 198 shown, against 123 with an empty store), and saves 570 key
  presses over the day: 10.96 presses per sentence without the store, 8.08 with it (7.6 per helped turn). Here
  the rule has a cost: in 43 of the 137 turns after a heard line the right said-before sentence comes second,
  because the model did not write it among its top three, so the first suggestion is right in 153 turns with
  the rule against 196 without it. Both sentences are on screen either way, so in this count (one tap on
  any suggestion, as on the phone) the presses are the same; with the remote, the second place costs one
  more press.
- **What needs the model.** The engine lets a said-before sentence lead when the model wrote it anywhere in
  its ranked list (up to seven sentences), and the saved runs kept only the top three. So the 3 above is a
  lower bound and the 43 an upper bound. `uv run python eval/phrase_day.py --ask --base-url
  http://127.0.0.1:8083/v1 --label 4b-fresh` asks the tuned 4B for the full lists (258 rounds) and replays
  them. The presses come from the saved key-press simulation; where the store showed the sentence the model
  did not, the turn costs the typing plus one tap.

### Measured delays

| Step | Median | Source |
|---|---|---|
| One round of suggestions as the app asks (a greedy request plus one request with `"n": 6`), 24 rounds | 0.611 s | [`eval/results/speed_bench_4b-q6k-lora-vulkan.json`](../eval/results/speed_bench_4b-q6k-lora-vulkan.json), `greedy+n6` |
| The same round as seven separate requests (the old way) | 1.206 s | same file, `separate` |
| Word alternatives, one request with `"n": 8` | 0.663 s | same file, `alt-n8` |
| The same round plus the fill request, which the app sends when fewer than three different sentences came back | 1.063 s | same file, `greedy+n6+fill3` |
| Through the app's engine on all 198 rows, one at a time: first list / full round | 0.946 s / 1.332 s | [`eval/results/local_score_4b-q6k-lora-vulkan_final.json`](../eval/results/local_score_4b-q6k-lora-vulkan_final.json), `median_first_seconds` / `median_seconds` |
| Answer buttons, one request, over the 346 rows | 0.144 s | [`eval/results/buttons_qr-0.8b-tuned-vulkan.json`](../eval/results/buttons_qr-0.8b-tuned-vulkan.json), `median_seconds` |

The app gives a suggestion round 1.5 s. The app-path run raised the limits to 20 s so that a queue on the
server would not cut rows short: 66 of its 198 rows took longer than 1.5 s, and 8 of the 123 exact@3 hits were
in the second or third place of such a row. So 62.1% is an upper bound for what the app shows in time;
`eval/local_score.py --app-budget` keeps the app's limits, and that run has not been made yet.

Other programs shared the GPU during these runs. The end-to-end times through the running hub in the
README's speed table (for example 609 ms median from the last key to the suggestions, 830 ms median from the
end of speech to the answer buttons) are in [`hub_timing_4b-q6k-lora-vulkan_2026-11-29.md`](../eval/results/hub_timing_4b-q6k-lora-vulkan_2026-11-29.md) and its
JSON, which holds every value; `uv run python tools/demo_drive.py --port <port> --timing 10 --json <file>`
and `--watch <seconds>` reproduce them against a running hub. The glasses' own drawing times are in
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
- **What hearing the other person is worth, measured.** The tuned 4B on the 198 rows twice, once as they are
  and once with every heard line replaced by `(nothing)`: on the 137 rows where the other person said
  something, **63.5%** exact with the heard line and **18.2%** without it (45.3 points; all rows: 53.0%
  against 21.7%;
  [`sentences_4b-tuned-vulkan_app-grammar_heard-nothing.md`](../eval/results/sentences_4b-tuned-vulkan_app-grammar_heard-nothing.md)).
- **Same letters, different question.** 30 minimal pairs
  ([`models/initials-expand/context_pairs.jsonl`](../models/initials-expand/context_pairs.jsonl)): the same
  letters after two different heard lines, two different wanted sentences. Written by an AI coding agent for
  this check (not the teacher, not people); letters computed by code; none of the 60 sentences is a training
  answer, 22 are within one word of one (`eval/leakage_check.py`'s rule; short sentences often are). Scored
  as a set on the first guess ([`eval/context_check.py`](../eval/context_check.py)): tuned 4B both right 4,
  one right 18, neither 8 (26 of 60 sentences; a different sentence for the two heard lines in 27 of 30);
  untouched 4B with the grammar 2 / 7 / 21 (11 of 60)
  ([`context_pairs_4b-tuned-vulkan.md`](../eval/results/context_pairs_4b-tuned-vulkan.md)). Exact match is
  strict: "the brown boots" for "the black boots" counts as wrong.
- **Honest about the limits.** Even the large cloud model gets the exact sentence on the first guess only
  about half the time on this test set (Gemini 3.8 Flash 52.0%, the tuned 4B 51.5%). The app is built
  around that: up to three suggestions instead of one (the right sentence is among them 62.1% of the time on
  the laptop), a tap on a wrong word to fix it, and the user's own earlier sentences ranked high. Exact match
  is a strict score: many sentences fit the same letters, and some test sentences cannot be guessed from
  the letters at all.

## What is not done

- The untouched baselines on the laptop are greedy first guesses; the untouched model was not run through the
  app's suggestion engine. The minimal pairs were written by an AI agent, not by people.
- No test set written by people; the test rows come from the same teacher as the training rows, and 72 of
  the 198 sentence test answers are within one word of a training answer.
- The training files are not published in this repo (their hashes are in the leakage results).
- The answer buttons' scale options are judged by an AI agent on 10 test rows, not scored against labels; no
  labelled set of open questions with options exists. The phrase-store replay used saved candidates (the top
  three per row), not the model's full ranked lists.
- The tuned adapters can only be downloaded with the author's distil labs account.
- The app-path scores were measured with raised time limits; the run with the app's own limits is not made.
- The glasses were not looked at while worn in the app, and the Flipper Zero was not tried on the real
  device.
- Listening was checked on synthetic speech clips only; the time from the end of speech to the answer
  buttons was not measured with a microphone.
- The hub's end-to-end timings were saved for scripted runs with the real models and a file-fed listener
  ([`hub_timing_4b-q6k-lora-vulkan_2026-11-29.md`](../eval/results/hub_timing_4b-q6k-lora-vulkan_2026-11-29.md)),
  not with a real voice in a room.
- The model runs on the laptop, not on the phone itself. English only.
