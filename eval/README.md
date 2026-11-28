# Evaluation on this laptop

Two scripts measure what the distil labs platform cannot: how often the exact sentence is among the three
suggestions the app shows, and how many key presses a user needs to say the exact sentence with corrections.
Both ask `oneletter.engine.SuggestionEngine` for suggestions exactly as the hub does (same prompt, grammar,
greedy plus sampled completions), with an empty phrase store, so no earlier sentences help.

Start the sentence model server on 127.0.0.1:8081 first (see `models/`), then:

```sh
uv run python eval/local_score.py --limit 30     # exact@1 and exact@3
uv run python eval/keypress_sim.py --limit 30    # key presses against typing in full
uv run python eval/local_score.py --fake         # dry run against the fake model, no server needed
```

Options shared by both: `--base-url`, `--contract`, `--test` (default `models/initials-expand/test.jsonl`),
`--limit`, `--concurrency` (default 2), `--timeout` (seconds per model request, default 20), `--samples`,
`--label` (name of the result files; default: the model id the server reports), `--config`, `--fake`.

Results go to `results/<script>_<label>.json` (every row, with what was shown) and `.md` (the table). Rows are
grouped by who spoke first (the other person, or the user starts), by what was typed (letters only, or with
whole words) and by length (2-4, 5-6, 7-9 words).

## The simulated user (`keypress_sim.py`)

1. Types the tokens of the Typed line: one press per character.
2. Looks at the three suggestions. If the exact sentence is there, taps it: one press.
3. Otherwise taps the first wrong word of the top suggestion (one press), then taps the right word if it is
   among the six alternatives (one press), or else types that word in full (one press per character).
4. The engine suggests again with the fixed words in place; back to step 2.

If the engine shows nothing, the user types the whole sentence in full on top of what they already pressed.
Typing in full costs the sentence's characters, spaces included. "Saved" is `1 - presses / full`.

## Answer buttons (`buttons_score.py`)

Scores the answer buttons on the 346-row test set (`models/quick-replies/test.jsonl`): the built-in rules
always, and a model when `--base-url` and `--model` are given. The model is asked exactly as the app asks it
(contract prompt, `Heard: ...`, JSON mode, temperature 0) and its answer goes through the app's own parser;
an answer the parser rejects counts as wrong for the model alone, and a third line shows what the app does
(the rules for those rows). "Exact" means the kind and every option are right.

```bash
uv run python eval/buttons_score.py
uv run python eval/buttons_score.py --base-url http://127.0.0.1:11434/v1 --model qwen3.5:4b --ollama
```

`--ollama` sends `reasoning_effort: none`: Ollama ignores llama.cpp's thinking switch, and a thinking model
spends its whole token budget on thinking. Results: `results/buttons_<label>.json` (every row with the raw
answer and its time) and `.md` (the table).
