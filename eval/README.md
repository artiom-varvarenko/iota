# Evaluation on this laptop

Two scripts measure what the distil labs platform cannot: how often the exact sentence is among the
suggestions the app shows (up to three), and how many key presses a user needs to say the exact sentence with
corrections. A third, `wordcomplete_baseline.py`, counts the presses on a word-completion keyboard with no
model, as a second baseline.
Both ask `oneletter.engine.SuggestionEngine` for suggestions exactly as the hub does (same prompt, grammar,
greedy plus sampled completions), with an empty phrase store, so no earlier sentences help (the app's rule
for them, first when nothing was heard or when the model also wrote them, else second, never comes into play).

Every headline number of these files is collected into `results.json` at the repo root by
`uv run python eval/collect_results.py` (`--check` compares without writing); `tests/test_results_json.py`
fails when the two disagree. The ten-minute guide to checking them is `docs/EVALUATION.md`.

Start the sentence model server first (see `models/`; the tuned 4B on 127.0.0.1:8083 is the default, the
2B on the CPU on :8081 an alternative), then:

```sh
uv run python eval/local_score.py --limit 30     # exact@1 and exact@3
uv run python eval/keypress_sim.py --limit 30    # key presses against typing in full
uv run python eval/local_score.py --fake         # dry run against the fake model, no server needed
uv run python eval/local_score.py --from-saved results/local_score_<label>.json    # summary again, no model
uv run python eval/keypress_sim.py --from-saved results/keypress_sim_<label>.json  # the same
```

Options shared by both: `--base-url`, `--contract`, `--test` (default `models/initials-expand/test.jsonl`),
`--limit`, `--concurrency` (default 2), `--timeout` (seconds per model request, default 20), `--samples`,
`--label` (name of the result files; default: the model id the server reports), `--config`, `--fake`,
`--app-budget` (keep the app's own time limits: 1.5 s per suggestion round, 2 s for alternatives, the config's
request timeout; without it the limits are raised to `--timeout`, so a queue on the server does not cut rows
short, and the scores are an upper bound for what the app shows in time). `--from-saved` recomputes the
summary and the table of a saved run from its rows; the summaries in `results/` were recomputed that way on
29 Nov 2026 when the columns below were added, with the rows unchanged.

`local_score.py` also counts how many suggestions were shown (`shown`: rows with 0, 1, 2 or 3), and, against
the app's limit of 1.5 s, how many rows took longer and how many exact@3 hits in place 2 or 3 came from them.

Results go to `results/<script>_<label>.json` (every row, with what was shown) and `.md` (the table). Rows are
grouped by who spoke first (the other person, or the user starts), by what was typed (letters only, or with
whole words) and by length (2-4, 5-6, 7-9 words).

## The simulated user (`keypress_sim.py`)

1. Types the tokens of the Typed line: one press per character.
2. Looks at the suggestions (up to three). If the exact sentence is there, taps it: one press.
3. Otherwise taps the first wrong word of the top suggestion (one press), then taps the right word if it is
   among the six alternatives (one press), or else types that word in full (one press per character).
4. The engine suggests again with the fixed words in place; back to step 2.

If the engine shows nothing, the user types the whole sentence in full on top of what they already pressed.
Typing in full costs the sentence's characters, spaces included. "Saved" is `1 - presses / full`. A sentence
reached by corrections counts as "fixed by taps only" when no word was typed in full, and as "fixed with a
typed word" when at least one was (a `type_word` step in its saved row).

## A keyboard with word completion (`wordcomplete_baseline.py`)

```sh
uv run python eval/wordcomplete_baseline.py --train <training upload.jsonl> --test models/initials-expand/test.jsonl
```

No model and no network. The keyboard offers three words before the first letter of each word and after every
letter: by how often they followed the previous word in the training answers, then by how often they occur.
One tap enters a word with its space. Built from the 10,224 training answers (each heard line and answer
once), on the 198 test rows: 11.1 presses per sentence, 57.6% saved, against 11.0 and 58.2% for the tuned 4B
(`results/wordcomplete_baseline.md`; 10.8 against 9.9 when the other person spoke first, 11.9 against 13.4
when the user starts). It counts no final press to speak, which favours it slightly.

## Answer buttons (`buttons_score.py`)

Scores the answer buttons on the 346-row test set (`models/quick-replies/test.jsonl`): the built-in rules
always, and a model when `--base-url` and `--model` are given. The model is asked exactly as the app asks it
(contract prompt, `Heard: ...`, JSON mode, temperature 0) and its answer goes through the app's own parser;
an answer the parser rejects counts as wrong for the model alone, and a third line shows what the app does
(the rules for those rows). "Exact" means the kind and every option are right.

```bash
uv run python eval/buttons_score.py
uv run python eval/buttons_score.py --base-url http://127.0.0.1:8082/v1 --model quick-replies
```

Results: `results/buttons_<label>.json` (every row with the raw
answer and its time) and `.md` (the table).

`buttons_scale_check.py` (no model) takes a saved run's raw answers and applies the app's whole path: the
model, the rules where its answer is unusable, then the scale rules (`oneletter.engine.scale_buttons`) on an
`open` answer. It recounts the model's contract score (unchanged by the scale rules) and lists every row
where scale options are added, with a judgement from `buttons_scale_judgements.json` (written by an AI agent
who read each row; the script fails when a listed row has none). Results: `results/buttons_scale_<label>.*`.

```bash
uv run python eval/buttons_scale_check.py
uv run python eval/buttons_scale_check.py --run eval/results/buttons_<label>.json --label <label>
```

## Own sentences first (`phrase_day.py`)

Replays the 198 test rows as a day with a real phrase store filling up, then the same day again, and the 30
minimal pairs with the other side's sentence stored, through the engine's own `_compose`, with and without
the heard-line rule. With no model it uses the saved suggestions (`results/local_score_4b-q6k-lora-vulkan_final.json`)
and the pairs' saved greedy answers; `--ask --base-url http://127.0.0.1:8083/v1` asks the tuned 4B for the
full ranked lists first and saves them as `results/phrase_day_candidates_<label>.json`. Key presses come from
the saved key-press simulation. Results: `results/phrase_day_<label>.*`.

## Speed of one round (`speed_bench.py`) and how the samples are asked for

```bash
uv run python eval/speed_bench.py --base-url http://127.0.0.1:8083/v1 --rounds 24 --label 4b-q6k-lora-vulkan
uv run python eval/local_score.py --base-url http://127.0.0.1:8083/v1 --concurrency 1 --sampling greedy+n
```

`speed_bench.py` times the model requests of one round of suggestions (and of word alternatives) on real test
rows, one round at a time, after a warm-up. `--sampling` picks how the engine asks: `greedy+n` (a greedy
request and ONE request with `"n"` samples, in parallel; the default), `n` (one request with samples + 1, no
greedy one) or `separate` (one request per sample, the old way). `--fill` passes the engine's `early`
callback, so it may fill empty slots with one more request at a higher temperature.

Measured on 29 Nov 2026 on the tuned 4B on :8083 (Radeon RX 7700S, llama.cpp Vulkan), while other programs
also used that server, so absolute times vary between runs:

| Way of asking | One round, median of 24 (speed_bench) | Exact@1 | Exact@3 | Median s per row (local_score, 198 rows) |
|---|---|---|---|---|
| separate: greedy + 6 requests (old) | 1.206 s | 51.0% | 60.6% | 1.17 |
| greedy+n: greedy + one request with n = 6 (kept) | 0.611 s | 51.0% | 61.6% | 0.91 |
| n: one request with n = 7 | 0.528 s | 50.0% | 61.6% | 0.55 |
| greedy+n, plus the fill request when slots are empty | 1.063 s when run in parallel | 51.0% | 62.6% | 0.92 to the first list, 1.27 filled (150 rows filled) |

Word alternatives: eight requests 1.315 s, one request with n = 8 0.663 s (median of 24). Key presses on the
first 50 rows: 11.1 per sentence, 57.4% saved (separate) and 11.2, 57.2% (one request).
Files: `results/speed_bench_4b-q6k-lora-vulkan.json`, `results/local_score_4b-q6k-lora-vulkan_<way>.*`,
`results/keypress_sim_4b-q6k-lora-vulkan_<way>_first50.*`.

All 198 rows with the settings the app uses (greedy+n with the fill), tuned 4B on :8083, 29 Nov 2026:

```sh
uv run python eval/keypress_sim.py --base-url http://127.0.0.1:8083/v1 --test models/initials-expand/test.jsonl \
    --sampling greedy+n --fill --label 4b-q6k-lora-vulkan_final
```

11.0 presses per sentence against 26.2 characters typed in full, 58.2% saved; 61.6% right at first look,
17.7% fixed by taps only, 20.7% fixed with at least one word typed in full, 0.0% typed in full
(`results/keypress_sim_4b-q6k-lora-vulkan_final.md`). The eval raises the engine's time limits to
`--timeout` (20 s); the app stops a round after 1.5 s.
Same settings with `local_score.py --concurrency 1 --sampling greedy+n --fill --label 4b-q6k-lora-vulkan_final`:
Exact@1 51.0%, Exact@3 62.1%, median 0.95 s to the first list and 1.33 s per row, 150 rows filled; three
suggestions shown in 63 rows, two in 39, one in 96; 66 rows took longer than 1.5 s, and 8 of the 123 exact@3
hits were in place 2 or 3 of such a row (`results/local_score_4b-q6k-lora-vulkan_final.md`).

## The tuned 4B alone, greedy (`models/runtime/check.py`)

`python3 models/runtime/check.py --url http://127.0.0.1:8083/v1 --rows 198 --grammar --predictions <the
platform's predictions.jsonl> --json results/check_4b-q6k-lora-vulkan_greedy-grammar.json` sends every test
row once, greedy, with the trained prompt and the app's grammar, and compares the answer with the reference
and with the platform's own prediction for that row. Result: 105 of 198 exact (53.0%); the platform's
predictions, scored by the same script on the same rows, 102 of 198 (51.5%, the platform's own score); the
two agree on 163 rows (`results/check_4b-q6k-lora-vulkan_greedy-grammar.json`, every row with both answers).

## Overlap between training and test data (`leakage_check.py`)

```sh
uv run python eval/leakage_check.py --train <training upload.jsonl> --test models/initials-expand/test.jsonl \
    --label initials-expand --scores eval/results/check_4b-q6k-lora-vulkan_greedy-grammar.json \
    --scores eval/results/local_score_4b-q6k-lora-vulkan_final.json
uv run python eval/leakage_check.py --train <training upload.jsonl> --test models/quick-replies/test.jsonl --label quick-replies
```

The training files are not in this repo; the results keep their row counts and SHA-256 hashes. Sentences
(`results/leakage_initials-expand.json`): 0 of 198 test answers occur among the 19,907 training answers; 6
test inputs (Heard and Typed) also occur in training, each with a different answer there; 0 input-answer
pairs are shared. Answer buttons (`results/leakage_quick-replies.json`): no Heard line of the 346 test rows
occurs in the 4,000 training rows; 288 test answers do, as expected for a task whose answers are mostly the
same few JSON objects (yes/no, open).

Near copies, one word replaced, added or dropped: 72 of the 198 sentence test answers are that close to a
training answer, 15 of them under the same Typed line, and 38 test inputs are that close to a training input
(56 Heard lines for the answer buttons). Without the 72 rows the tuned 4B scores 45.2% greedy (57 of 126),
42.1% in the platform's predictions and 51.6% among the app's suggestions; without the 15, 53.0% greedy (97
of 183). Every count and the row numbers are in the result files.

## Untouched baselines, hearing, minimal pairs and looks (29 Nov 2026)

```sh
uv run python eval/sentence_baselines.py --lora-scale 0 --label 4b-untouched-vulkan_app-grammar   # adapter off per request
uv run python eval/sentence_baselines.py --lora-scale 0 --few-shot eval/fewshot_initials-expand.json --label ...
uv run python eval/sentence_baselines.py --heard-nothing --label 4b-tuned-vulkan_app-grammar_heard-nothing
uv run python eval/context_check.py --label 4b-tuned-vulkan          # the 30 pairs in models/initials-expand/context_pairs.jsonl
uv run python eval/buttons_score.py --base-url http://127.0.0.1:8082/v1 --model quick-replies --lora-scale 0 --label qr-0.8b-untouched-vulkan
uv run python eval/looks_count.py                                    # no model: looks per sentence from the saved rows
```

`sentence_baselines.py` asks one row at a time with the contract prompt, the app's grammar
(`oneletter.llm.build_grammar`, off with `--no-grammar`), greedy decoding and thinking off; `--lora-scale 0`
sends llama.cpp's per-request adapter field, so the running server answers as the untouched base model.
`--few-shot` puts training rows before the test row as earlier turns. Results: `results/sentences_<label>.*`,
`results/context_pairs_<label>.*`, `results/looks_count.*`. See docs/EVALUATION.md, "Three untouched
baselines".

## A second adapter and the short-answer test (29 Nov 2026; not the app's model)

Files with `4b-5c33b67a` in the name are B3, a later training (one epoch on 47,190 rows) that was tried and
not adopted; files with `4b-6c3bc265` are the app's model (round 1), rerun next to it on a server that held
both adapters. `_short-v1` files are scored on `models/initials-expand/test_short_v1.jsonl` (255 rows,
`sentence_baselines.py --test`); the others on the 198-row test set. `film_lines_*` play the scripted demo
conversation through the app's engine, five runs per line (`_idle`: with nothing else on the GPU). Why B3 was
not adopted, and every platform score of the later trainings: `models/README.md`, "What we tried after
round 1".
