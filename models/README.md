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
- `config.yaml`: the training configuration sent to the platform.
- `test.jsonl`: the reviewed test set (198 rows for sentences, 346 for answer buttons).
- `scores.json`: the scores the platform measured on that test set.

## How they were trained

1. **Task and test set.** We wrote the task description and had the platform's teacher model
   (zai.glm-5.3-low-thinking) generate test rows. Every row was read by hand; padded, ungrammatical or
   unguessable rows were dropped, which left 198 rows for the sentence model and 346 for the answer buttons.
2. **Training data.** The teacher wrote the training sentences on the platform. For the sentence model,
   `initials-expand/fix_rows.py` then threw away the teacher's own `Typed:` line and computed it from the
   sentence by rule (the first letter of every word; in some rows one or two content words typed in full), so
   every label is exact. Any answer that appears in the test set is removed from the training data.
3. **Fine-tuning.** LoRA fine-tuning of Qwen3.5 students on the platform (`config.yaml`: 5 epochs on 19,907
   rows for the sentence model, learning rate 2e-4, batch 16).
4. **Evaluation.** The platform scores the untouched student, the tuned student and the teacher on the same
   test set.

## Scores (measured on the distil labs platform, 28 Nov 2026)

Sentence model, 198 reviewed test rows, exact sentence on the first guess:

| Model | Untouched | Tuned |
|---|---|---|
| Qwen3.5-0.8B | 0.0% | 38.9% (5 epochs, 19,907 training rows) |
| Qwen3.5-2B (the CPU fallback) | 2.0% | 44.4% (5 epochs, 19,907 training rows) |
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
shows three suggestions and lets the user tap a wrong word to correct it.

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
| The same, with the rules for its 2 unusable answers (what the app does) | 99.1% | 94.8% | 98.6% | 86.6% | 99.0% | 0.144 s |

The rules were corrected after reading their mistakes on this same test set, so their number is
optimistic; before that correction they scored 94.5% kind right and 77.2% exact. The model run files also
hold a rules row, scored with the rules of that time (82.9%, one choice row fewer). The app asks the tuned 0.8B
on port 8082 (`[buttons]` in `config.example.toml` and the built-in defaults) and falls back to the rules
when it does not answer within `[buttons] timeout`.

```bash
uv run python eval/buttons_score.py                                                   # the rules
uv run python eval/buttons_score.py --base-url http://127.0.0.1:8082/v1 --model quick-replies
```

Platform ids, sentence model: tuned 4B `6c3bc265-bcce-4a2b-8a2d-05ba49f9de49`, tuned 2B
`de517c36-06ba-41d7-bb58-e3912cd9edb9`, tuned 0.8B `c43b0bc2-e1ae-4c6b-99e2-1f222dffed58`. Answer buttons:
tuned 0.8B `fae7eb3c-3846-40b2-8643-3ab4e49533c5`.

## Run them on the laptop (`runtime/`)

The scripts keep every downloaded or generated file in a runtime folder outside the repo
(`$ONELETTER_RUNTIME`, or the first argument). Downloads resume after a network drop: run the script again.

```bash
export ONELETTER_RUNTIME=$HOME/oneletter-runtime
models/runtime/fetch.sh      # llama.cpp release + source, base GGUFs, base configs, tuned adapters (distil CLI)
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

The GPU servers need llama.cpp's Vulkan release unpacked under `dl/vulkan/` in the runtime folder (the header
of `serve_gpu.sh` lists the expected files). `DEVICE` picks the GPU (`--list-devices` shows them). The two
GPU servers took 5.3 of 8.2 GB of graphics memory; the recogniser server about 0.7 GB more.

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
