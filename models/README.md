# The models

Two small models, both trained on the [distil labs](https://www.distillabs.ai) platform. Both run on the laptop
through llama.cpp, with no internet.

| Folder | Job | Input | Output |
|---|---|---|---|
| `initials-expand/` | write the sentence from one letter per word | `Heard: <what was said or (nothing)>`<br>`Typed: <tokens>` | the sentence, lower case, no punctuation except apostrophes |
| `quick-replies/` | answer buttons for what was heard | `Heard: <what was said>` | `{"kind": "yes_no" \| "choice" \| "open", "options": [...]}` |

Each folder holds:

- `job_description.json`: the contract. Its `task_description` is the system prompt the model was trained
  with, verbatim. The app sends exactly this text; changing it voids every score below.
- `config.yaml`: the configuration the training data was generated with on the platform (its `student` and
  `tuning` lines are those of one of the trainings, the 2B; `train_generation_target` is per generation run).
- `test.jsonl`: the reviewed test set (198 rows for sentences, 346 for answer buttons).
- `scores.json`: the scores the platform measured on that test set, as a short table.
- `platform/`: what the platform itself recorded, unchanged. `metrics.json` is the export of every training
  job (its id, its dataset id, the untouched model's and the tuned model's scores) and of the teacher and
  Gemini evaluations; `scores.json` must equal it (`tests/test_model_scores.py`). `predictions_*.jsonl` are the
  platform's per-row answers of the tuned models and of the evaluations (the platform publishes none for the
  untouched models). `config_tuned-*.yaml` is the platform's record of the training settings of each model
  the app uses (and of the 2B), as it comes with the downloaded model.
- `initials-expand/data_provenance.json`: where the sentence model's training and test rows came from, with
  every count `fix_rows.py` printed and the SHA-256 of the training file it wrote.

## How they were trained

1. **Task and test set.** We wrote the task description and had the platform's teacher model
   (zai.glm-5.3-low-thinking) generate test rows. Every row was read by hand; padded, ungrammatical or
   unguessable rows were dropped, which left 198 rows for the sentence model and 346 for the answer buttons.
2. **Training data.** The teacher wrote the training sentences on the platform. For the sentence model,
   `initials-expand/fix_rows.py` then threw away the teacher's own `Typed:` line and computed it from the
   sentence by rule (the first letter of every word; in some rows one or two content words typed in full), so
   every label is exact. Any answer that appears in the test set is removed from the training data.
3. **Fine-tuning.** LoRA fine-tuning of Qwen3.5 students on the platform: 5 epochs on 19,907 rows for the
   sentence model, learning rate 2e-4, batch 16 (the 4B: batch 4 with 4 accumulation steps); 3 epochs on
   4,000 rows for the answer-buttons 0.8B. The exact settings of each shipped model are in
   `*/platform/config_tuned-*.yaml`. The 19,907 rows came from six generation runs (11,396 rows), from which
   `fix_rows.py` dropped 930 repeated pairs, 143 rows whose answer is in the test set and 99 answers outside 2
   to 9 words, and wrote each of the 10,224 remaining pairs once as letters only and, for answers of four or
   more words, once more with one or two words typed in full (`initials-expand/data_provenance.json`).
4. **Evaluation.** The platform scores the untouched student, the tuned student and the teacher on the same
   test set.

## Scores (measured on the distil labs platform, 28 Nov 2026)

Sentence model, 198 reviewed test rows, exact sentence on the first guess:

| Model | Untouched | Tuned |
|---|---|---|
| Qwen3.5-0.8B | 0.0% | 38.9% (5 epochs, 19,907 training rows) |
| Qwen3.5-2B (can run on the CPU instead) | 2.0% | 44.4% (5 epochs, 19,907 training rows) |
| **Qwen3.5-4B** (the model the app uses, on the GPU) | 6.6% | **51.5%** (5 epochs, 19,907 training rows) |
| Teacher, zai.glm-5.3-low-thinking | | 44.9% and 42.9% (two runs) |
| Gemini 3.8 Flash | | 52.0% |

Tuned 4B by situation: the other person spoke first 60.6%; the user starts with nothing heard 31.1%;
letters only 48.3%; one or two whole words typed 61.2%; 2 to 4 words 55.6%; 5 to 6 words 57.6%; 7 to 9
words 41.2%.

Tuned 2B by situation: the other person spoke first 50.4%; the user starts with nothing heard 31.1%;
letters only 38.9%; one or two whole words typed 61.2%; 2 to 4 words 51.1%; 5 to 6 words 51.8%; 7 to 9
words 30.9%.

Exact match on the first guess is a strict score: many sentences fit the same letters. That is why the app
shows up to three suggestions and lets the user tap a wrong word to correct it.

Answer buttons, 346 reviewed test rows, exact kind and options: tuned Qwen3.5-0.8B (3 epochs, 4,000 rows,
`fae7eb3c-...`) 94.8%, against 21.4% untouched; tuned 0.8B, 5 epochs 94.5%; tuned 2B 94.2%; teacher 92.5%
(two runs); Gemini 3.8 Flash 90.2%.

### Answer buttons on the laptop

Measured on this laptop on the same 346 rows with `eval/buttons_score.py` (results in
`eval/results/buttons_rules.md` and `eval/results/buttons_qr-0.8b-tuned-vulkan.md`). "Exact" means the kind
and every option are right.

| Answer buttons | Kind right | Exact | Yes/no exact | Choice exact | Open exact | Median time |
|---|---|---|---|---|---|---|
| Built-in rules (`oneletter/engine.py`, current code; `eval/results/buttons_rules.md`) | 97.4% | 83.2% | 99.3% | 50.0% | 99.0% | no model call |
| Tuned 0.8B, llama.cpp Vulkan on the GPU, JSON mode | 98.6% | 94.5% | 98.6% | 85.7% | 99.0% | 0.144 s |
| The same, with the rules for its 2 unusable answers (the model's part of what the app does) | 99.1% | 94.8% | 98.6% | 86.6% | 99.0% | 0.144 s |

These rows score the contract only: the kind (`yes_no`, `choice`, `open`) and the options. The app then
adds options from rules (kind `scale`, `oneletter/engine.py` `scale_buttons`) when the answer is `open` and
the question asks for an amount, a time or a feeling; the contract has no such kind and the model never
writes one, so its score above is unchanged (recounted from the saved answers with the current code: 327
and 328 of 346). On the test set the scale rules add options on 10 of the 96 rows labelled open and on none
labelled otherwise, the same 10 with or without the model; so the app's buttons equal the label in 318
rows. Judged by an AI coding agent, not scored: 7 helpful, 1 harmless, 2 wrong
(`eval/buttons_scale_check.py`, `eval/results/buttons_scale_qr-0.8b-tuned-vulkan.md`).

The rules were corrected after reading their mistakes on this same test set, so their number is
optimistic; before that correction they scored 94.5% kind right and 77.2% exact. The model run files also
hold a rules row, scored with the rules of that time (82.9%, one choice row fewer). The app asks the tuned 0.8B
on port 8082 (`[buttons]` in `config.example.toml` and the built-in defaults) and falls back to the rules
when it does not answer within `[buttons] timeout`.

```bash
uv run python eval/buttons_score.py                                                   # the rules
uv run python eval/buttons_score.py --base-url http://127.0.0.1:8082/v1 --model quick-replies
uv run python eval/buttons_scale_check.py                                             # scale options, no model
```

Platform ids, sentence model: tuned 4B `6c3bc265-bcce-4a2b-8a2d-05ba49f9de49`, tuned 2B
`de517c36-06ba-41d7-bb58-e3912cd9edb9`, tuned 0.8B `c43b0bc2-e1ae-4c6b-99e2-1f222dffed58`. Answer buttons:
tuned 0.8B `fae7eb3c-3846-40b2-8643-3ab4e49533c5`.

## What we tried after round 1 (29 Nov 2026; none of it is in the app)

The app still uses round 1's tuned 4B (`6c3bc265`, 51.5% above). On the morning of submission day we trained
fourteen more students to close a gap found by hand: after "How long would you like to stay?" the letters
`a c o h` gave "about century of happiness" instead of "a couple of hours". Every score below is the
platform's own, exported unchanged in [`initials-expand/platform/later_runs.json`](initials-expand/platform/later_runs.json)
(`tests/test_model_scores.py` checks it; `eval/collect_results.py` reads every number into `results.json`).

**How the data grew.** Round 1: 19,907 rows. Round 2: round 1's rows, less those whose answer is in the new
short-answer test, plus 8,277 short-answer rows (durations, amounts, times, places, prices), 28,144 rows. The
sweep: those rows plus 19,046 rows from four more generation runs with round 1's settings, 47,190 rows (and a
cut of 32,873 rows so that a two-epoch run would end in time). The rule stayed: no answer of either test set
is in any training file.

| Run | Student | Training rows | Epochs | What changed | Exact, 198 rows |
|---|---|---|---|---|---|
| Round 1 (in the app) | Qwen3.5-4B | 19,907 | 5 | | 51.5% |
| W6 (control) | Qwen3.5-4B | 19,907 | 3 | nothing | 51.0% |
| W2 | Qwen3.5-4B | 19,907 | 3 | learning rate 1e-4 (control: 2e-4) | 52.0% |
| W3 | Qwen3.5-4B | 19,907 | 3 | learning rate 4e-4 | 49.0% |
| W4 | Qwen3.5-4B | 19,907 | 3 | LoRA rank 128 (control: 64) | 50.0% |
| W5 | Qwen3.5-4B | 19,907 | 3 | effective batch 32 (control: 16) | 52.5% |
| W1 | Qwen3-4B-Instruct-2507 | 19,907 | 3 | another student | 47.5% |
| S2.1 | Qwen3.5-4B | 28,144 | 2 | + short-answer rows | 51.5% |
| S2.2 | Qwen3.5-4B | 28,144 | 3 | + short-answer rows | 49.5% |
| S2.3 | Qwen3.5-2B | 28,144 | 4 | + short-answer rows | 46.0% |
| B1 | Qwen3.5-4B | 32,873 | 2 | + some new general rows | 55.6% |
| B2 | Qwen3.5-4B | 47,190 | 2 | + all new general rows | 56.1% |
| **B3** | **Qwen3.5-4B** | **47,190** | **1** | + all new general rows | **58.1%** |
| B4 | Qwen3.5-2B | 47,190 | 5 | + all new general rows | 49.0% |

**What moved the score: data.** The 4B rose from 51.5% (28,144 rows) to 55.6% (32,873) and 56.1% (47,190)
at two epochs, and to 58.1% with one epoch on 47,190 rows; the 2B from 44.4% (round 1) to 46.0% and 49.0%.
**What did not:** the training settings (against the control's 51.0%: 49.0% to 52.5%), the number of
epochs (19,907 rows: 5 epochs 51.5%, 3 epochs 51.0%; 28,144 rows: 2 epochs 51.5%, 3 epochs 49.5%; 47,190 rows:
1 epoch 58.1%, 2 epochs 56.1%, the latter with another batch layout), and the other 4B student (47.5%). The untouched Qwen3.5-4B, scored
by the platform in each of these jobs, moved between 4.5% and 8.1% on the same 198 rows (6.6% in round 1's
job, the number quoted above): the platform's untouched score is itself noisy by a few rows.

**The short-answer test** (`initials-expand/test_short_v1.jsonl`, 255 rows, 2 to 6 words, 55 with a whole word
typed): a separate generation with the same settings as the short-answer training rows, every row read by
hand, no answer shared with training. Because it is in the training rows' style, part of the gain on it is
the model learning that style; the teacher and Gemini see no such data. Scores (exact on the first guess):

| On the 255 short-answer rows | Exact | How it was measured |
|---|---|---|
| Untouched Qwen3.5-4B | 5.1% | platform, in S2.4's job |
| Teacher, zai.glm-5.3-low-thinking (two runs) | 46.7% and 46.7% | platform evaluations |
| Gemini 3.8 Flash | 61.2% | platform evaluation |
| **Round 1 4B (the app's model)** | **41.2%** | hosted on the platform, temperature 0 (laptop, greedy with the app's grammar: 41.6%) |
| S2.1 (round 2 4B) | 69.0% | hosted on the platform, temperature 0 |
| S2.4 (S2.1's recipe, scored by its own job) | 71.0% | platform |
| B3 | 67.8% | hosted on the platform, temperature 0 (laptop: 67.5%) |

The hosted runs' answers are in `initials-expand/platform/predictions_deployed-*.jsonl` and recount to these
scores. Hosted the same way, B3 scored 56.6% on the 198 rows (its job: 58.1%); on the laptop, greedy with the
app's grammar, 56.6% against the app model's 53.0%
([`eval/results/sentences_4b-5c33b67a-vulkan_app-grammar.md`](../eval/results/sentences_4b-5c33b67a-vulkan_app-grammar.md),
[`..._short-v1.md`](../eval/results/sentences_4b-5c33b67a-vulkan_app-grammar_short-v1.md)).

**Why B3 is not in the app.** It scores higher on both tests, but through the app's suggestion engine it
changed three lines of the scripted conversation in the demo video (for "And what would you like to drink?"
with `t c p` it offers "the coke please" and not "the coffee please"; "spoon" is no longer among the
alternatives for "sandwich"), five runs of five each, while round 1's model passes every line
([`eval/results/film_lines_4b-5c33b67a_idle.md`](../eval/results/film_lines_4b-5c33b67a_idle.md),
[`film_lines_4b-6c3bc265_idle.md`](../eval/results/film_lines_4b-6c3bc265_idle.md)). On submission day there
was no time to re-check the app with a new model, so every other number in this repo is round 1's model.
Platform ids: B3 `5c33b67a-1738-487b-8f16-c27dd3e6da93`, S2.1 `0e905832-5a3c-422d-bb29-cb785f37d9e1`; the rest
are in `later_runs.json`.

## Run them on the laptop (`runtime/`)

The scripts keep every downloaded or generated file in a runtime folder outside the repo
(`$ONELETTER_RUNTIME`, or the first argument). Downloads resume after a network drop: run the script again.

```bash
export ONELETTER_RUNTIME=$HOME/oneletter-runtime
models/runtime/fetch.sh      # llama.cpp CPU + Vulkan builds + source, base GGUFs and configs, tuned adapters
models/runtime/convert.sh    # adapters -> GGUF LoRA files (CPU-only torch in a venv in the runtime folder)
models/runtime/serve.sh      # CPU: llama-server on 127.0.0.1:8081, 8 parallel slots, thinking off (2B)
models/runtime/serve_gpu.sh "$ONELETTER_RUNTIME" 4b       # GPU (Vulkan): tuned 4B sentences on 127.0.0.1:8083
models/runtime/serve_gpu.sh "$ONELETTER_RUNTIME" buttons  # GPU (Vulkan): tuned 0.8B answer buttons on :8082
models/runtime/serve_stt.sh "$ONELETTER_RUNTIME" gpu      # whisper.cpp server, Whisper small.en, on :8085
python3 models/runtime/check.py --rows 30 --parallel 8 [--predictions <platform predictions.jsonl>] [--grammar]
```

How it is served: llama.cpp's `llama-server` loads an 8-bit GGUF of the untouched base model and applies the
tuned LoRA adapter on top (`--lora`). This needs only the base model's `config.json` to convert the adapter,
not the full base weights, which matters on a slow network. The documented alternative is to merge the
adapter into the full base model (distil labs' `merge.py`), convert with `convert_hf_to_gguf.py` and quantise
with `llama-quantize`; it gives a single file but needs about 4.5 GB of base weights and torch with PEFT.

The server speaks the OpenAI chat API (`POST /v1/chat/completions`) and accepts a GBNF `grammar` per request.
The app uses it to force one word per typed token, with the right first letter.

`check.py` sends test rows with the trained system prompt and greedy decoding and reports how many match the
reference exactly, how many agree with the platform's own predictions, and the time per request alone and
with several in parallel.

`fetch.sh` unpacks llama.cpp's Vulkan release under `dl/vulkan/` in the runtime folder, where `serve_gpu.sh`
looks for it. `DEVICE` picks the GPU (`--list-devices` shows them); `NO_LORA=1` serves the untouched base
model, for the untouched baseline (use another `PORT`). The two GPU servers took 5.3 of 8.2 GB of graphics
memory; the recogniser server about 0.7 GB more (read from the graphics driver, not saved as a file).

The tuned adapters come from `distil slm download`, which needs a signed-in distil labs account; they are
not published elsewhere yet. Everything else `fetch.sh` downloads is public and pinned by SHA-256. To check
that a rebuilt runtime is the one the laptop scores were measured with, compare these SHA-256 values (a
rerun of `fetch.sh` and `convert.sh` on 29 Nov 2026 gave exactly these GGUF LoRA files):

| File in the runtime folder | SHA-256 |
|---|---|
| `models/initials-expand-4b/model-adapter/adapter_model.safetensors` (`6c3bc265`) | `95bf6484c9581a4e41cc98903c7800be4b9a176d9a44be276a7aef7bce83e415` |
| `models/quick-replies-0.8b/model-adapter/adapter_model.safetensors` (`fae7eb3c`) | `0226d145f8f2af27160066dd2e139576c1bc3928e2781411bf2c0457f71d27bd` |
| `gguf/initials-expand-4b-lora-f16.gguf` | `ccd5b18a2a986e8e0b43609b94c8053251220bb9b2e5d7df130316c548d7ba36` |
| `gguf/quick-replies-0.8b-lora-f16.gguf` | `823c1637dd0e3374e3acd4a14994d03f86eb1e8562c9100f1094d0a2cfbb7c2c` |
| `gguf/initials-expand-2b-lora-f16.gguf` | `f2d8a2a9670cef241cfd2679bf57b1130965bbf3a580315c69c44527327ba5ea` |
| `gguf/initials-expand-0.8b-lora-f16.gguf` | `daa45191e9d6f4f0e2050a3634934f6d90b1e14f59457ff067f9a9052d8397f9` |
| `base/Qwen3.5-4B-Q6_K.gguf` (also checked by `fetch.sh`) | `fdedd781c9ce676ab66b018ca247ff78e8a33c98098a822c1e2d5075e7718f66` |

### Measured on the laptop (GPU, 29 Nov 2026)

| Port | Model | One request | Notes |
|---|---|---|---|
| 8083 | tuned 4B, Q6_K base + LoRA | 0.211 s | 8 requests at once 1.010 s; one request with `"n": 6` 0.515 s; all 198 test rows greedy with the app's grammar: 105 exact, 53.0% (the platform's own predictions: 102, 51.5%), `eval/results/check_4b-q6k-lora-vulkan_greedy-grammar.json` |
| 8082 | tuned 0.8B answer buttons, Q8_0 base + LoRA | 0.144 s (346 rows) | `eval/results/buttons_qr-0.8b-tuned-vulkan.md` |

One round of suggestions as the app sends it (a greedy request plus one request with `"n": 6`, in
parallel), `uv run python eval/speed_bench.py --base-url http://127.0.0.1:8083/v1 --rounds 24`: median 0.611 s, against 1.206 s for seven separate requests
(`eval/results/speed_bench_4b-q6k-lora-vulkan.json`; measured while other work shared the server).

### Measured on the laptop (tuned 2B on the CPU, 28 Nov 2026)

Framework 16, CPU only (llama.cpp b12842 CPU build, 8 threads), base `Qwen3.5-2B-Q8_0.gguf` plus the tuned
LoRA, 8 slots. `python3 models/runtime/check.py --rows 30 --parallel 8 [--grammar] --predictions <platform
predictions.jsonl>` on the first 30 test rows, greedy:

| | Exact (of 30) | Platform's own model, same rows | Same answer as the platform | One request (median) | 8 requests at once (median each) |
|---|---|---|---|---|---|
| With the app's grammar | 16 | 15 | 22 | 0.37 s | 0.63 s |
| Without grammar | 16 | 15 | 22 | 0.40 s | not comparable (first run after load: 8.4 s) |

The local 8-bit model with a runtime LoRA scores like the platform's model on these rows, though it does not
give the same sentence every time. Whole-test-set numbers from the app's own path are in `eval/results/`.
