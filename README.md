# Iota

[![CI](https://github.com/artiom-varvarenko/iota/actions/workflows/ci.yml/badge.svg)](https://github.com/artiom-varvarenko/iota/actions/workflows/ci.yml)
![Licence: Apache-2.0](https://img.shields.io/badge/licence-Apache--2.0-blue)

> **In short.** People who cannot speak type one letter per word; a tuned Qwen3.5-4B on the laptop GPU,
> which has also heard the other person, writes the sentence, and the laptop speaks it once the user picks
> it. A tuned Qwen3.5-0.8B turns questions into one-tap answer buttons. No internet at run time.
>
> | Result (reviewed test sets) | Untouched | Tuned, platform | Tuned, this laptop |
> |---|---|---|---|
> | Sentences, exact on the first guess (198 rows) | 6.6% | 51.5% (+44.9 points) | 51.0%, the app's first suggestion (53.0% with the greedy check script) |
> | Sentences, best run so far (B3, `5c33b67a`): trained on submission morning on 2.4 times the data; a second seed scored 55.1%; not the app's default, the app and the film use the 51.5% model (why: "What we tried on submission day" below) | 6.6% | 58.1% (+51.5 points) | 56.6% with the greedy check script |
> | Sentences: untouched 4B on this laptop with the app's grammar and prompt (same server, adapter off) | 12.1% | | 53.0% (+40.9 points) |
> | Sentences: the same, plus four worked examples from the training data in the prompt (the stronger untouched baseline) | 17.2% | | 53.0% (+35.9 points) |
> | Answer buttons, exact JSON answer (346 rows) | 21.4% | 94.8% (+73.4 points) | 94.5% (94.8% with the rules for its 2 unusable answers) |
> | Answer buttons: first column the app's own fallback, the built-in rules alone (no model; optimistic, see below) | 83.2% | | 94.8% (+11.6 points) |
> | Key presses saved against typing in full (simulated user, 198 rows) | | | 58.2% (a word-completion keyboard with no model: 57.6%) |
> | Looks at the suggestions per sentence (same simulation): type the letters blind, look once | | | 1.59 (word completion: at least 5.65, one per word) |
> | Hearing the other person: tuned 4B on the 137 rows where something was heard, heard line replaced by `(nothing)` | | | 18.2% (63.5% with it) |
>
> The right sentence is among the suggestions shown 62.1% of the time (up to three are shown; in 96 of the 198
> rows only one). Of the sentences that were not, the simulated user fixed 35 of 76 by taps alone; the other
> 41 needed at least one word typed in full.
>
> The answer-button scores are the tuned model's on its own contract (yes/no, choice or open). On top of it
> the app adds options from rules (kind `scale`) to open questions about an amount, a time or a feeling: on
> 10 of the 96 rows labelled open, none labelled otherwise; the model's 327 and 328 of 346 are unchanged
> (recounted from the saved answers). An AI agent read the 10: 7 helpful, 1 harmless, 2 wrong
> (`eval/results/buttons_scale_qr-0.8b-tuned-vulkan.md`).
>
> **Read with care.** The untouched scores in the first column are the platform's own (exported in
> [`models/*/platform/metrics.json`](models/initials-expand/platform/metrics.json), no grammar). On the laptop
> the same server answers as the untouched model when the adapter is switched off for a request: without the
> grammar it scores 6.6% there too (13 of 198, the same count as the platform's; the platform publishes no
> per-row answers for it, so only the count can be compared); the app's grammar alone lifts it to 12.1%, and
> four worked examples from the training data on top to 17.2% (a second set of four: 13.6%; the better set is
> the one quoted). So the grammar is worth 5.6 points and the examples 5.1 more, and the tuned 4B stays 35.9
> points above the strongest untouched baseline we ran. These are greedy first guesses from a script, not the
> app's three suggestions. Answer buttons: the untouched 0.8B, run the same way, gets 23.4% (the platform:
> 21.4%).
> 72 of the 198 sentence test answers are within one word of a training answer; without those rows the tuned
> 4B scores 45.2% with the greedy check script (57 of 126) and 42.1% in the platform's own predictions (53 of
> 126). A keyboard with word completion built from the same training
> answers needs 11.1 presses per sentence against 11.0 for the tuned 4B: Iota saves more when the other
> person spoke first (9.9 against 10.8 presses) and fewer when the user starts (13.4 against 11.9).
>
> Every headline number links to its file in [docs/EVALUATION.md](docs/EVALUATION.md) (how to check the
> project in ten minutes) and is collected in [results.json](results.json); the few numbers that were only
> printed and not saved (`tools/listen_check.py`, the glasses' drawing times, graphics memory)
> say so where they appear. Agents: see [AGENTS.md](AGENTS.md).
>
> Quick start with fakes (no model, microphone, voice or glasses; about a minute). With `--fake-llm` the
> sentences are nonsense words that fit the letters, and the phrase store is kept in memory:
> ```bash
> uv sync && uv run pytest -q && uv run python -m oneletter --fake-llm --no-mic --no-voice
> ```
> Then open `http://127.0.0.1:8765/stage` (or `/stage?demo=1` for a scripted demo).

Iota is for people who cannot speak. The user types only the first letter of each word. A small
language model running on the laptop has also heard what the other person just said, and it writes the
sentence the user most likely means. Nothing is said until the user picks a sentence, and then the laptop
speaks it.

Example: the other person asks "Do you want something to drink?". The user types `i w l a c o t p`, and
the app offers "I would like a cup of tea please".

Everything runs with no internet. The only network traffic is the local model server on 127.0.0.1,
Bluetooth to the glasses and the remote, and the phone talking to the laptop on the local network.

Built at BIG BERLIN HACK, 28 and 29 November 2026, for the distil labs track "Going Offline". English
only in this version. The name: an iota is the smallest letter, and one letter per word is all the user
types. The code package is still called `oneletter`, from the working title "One Letter".

## Who it is for

People who understand speech and can read, but cannot speak: for example after a stroke, with ALS or
motor neurone disease, after a laryngectomy, or with a tracheostomy. Typing a full sentence letter by
letter is slow, and conversations do not wait. Iota cuts the typing down to one key per word, and
to no keys at all when the other person asked a yes/no question or offered choices.

## How it works

```
   other person speaks
           |
           v
  +-----------------+     transcript     +-------------------------------------------+
  | laptop mic      | -----------------> |  hub on the laptop (python -m oneletter)  |
  | whisper.cpp GPU |                    |                                           |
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
  | G1 glasses      | text and boxes,    |                                           |
  | (Glassly fw)    | taps back, BLE     |                                           |
  +-----------------+                    +-------------------------------------------+
                                                   |
                                                   v
                                          stage page (big screen)
```

1. The other person speaks. The laptop microphone records the utterance and Whisper small.en, kept loaded
   in a whisper.cpp server on the laptop GPU, transcribes it (recognition starts during the silence wait). (For demos without a microphone, the stage page has a field to type what was "heard".) When the
   microphone caught chatter or misheard, one tap on the x of the phone's heard box (or Delete on the stage)
   drops the line: its answer buttons go and the letters already typed are suggested again without it.
2. If it was a question with obvious answers ("tea or coffee?", "are you cold?"), answer buttons appear at
   once: Yes / No, or the choices that were offered. One tap answers.
3. Otherwise the user types one letter per word on the phone. A token longer than one letter is a whole
   word typed in full, for names or rare words.
4. When the user pauses for 80 ms after a key, the hub asks the model for the sentence (a newer key cancels
   the round). It sends one greedy request and one request for six samples (`"n": 6`) in parallel, each
   forced by a grammar to have one word per typed token starting with that letter. The answers are
   counted, and up to three of the most frequent are shown. When fewer than three different sentences came
   back, those are shown at once and one more request tries to fill the empty rows (the samples often agree,
   so one or two suggestions are common). A sentence the user has said before
   that fits the letters is shown first when nothing was heard, or when the model also wrote it for what was
   heard; otherwise the model's best guess is first and the sentence said before is second. A one-letter
   word that is already settled ("I", "a") is kept in upper case, so it stays that word and is never read
   as a first letter.
5. If a suggestion is nearly right, the user taps the wrong word, picks another word with the same first
   letter, and the rest of the sentence is formed again around it.
6. The user picks a sentence (a tap on the phone, OK on the remote, or a tap on the right temple of the
   glasses). Only then is it spoken; its audio was already prepared in the background while the options
   were shown. The sentence is stored, so it ranks first the next time. Measured by replaying the test rows
   with the store filling up (`eval/phrase_day.py`, no model, from the saved suggestions): after another
   question with the same letters (the 30 minimal pairs, both orders), the sentence said before would be
   first, and wrong, in 60 of 60 turns without the heard-line rule and in 3 of 60 with it (at least 3: the
   saved runs hold only the model's top three); the model's own guess is then first and right in 26. On a
   second day of exactly the same 198 turns (the store's best case) the store puts the user's sentence among
   the three in all 198 (123 without it), and presses per sentence drop from 10.96 to 8.08 in the
   simulation; the rule's cost there is up to 43 of the 137 heard turns, where the right sentence said
   before comes second instead of first.

The glasses show what was heard and the reply options in the user's view. The Flipper Zero, held at the
side, moves the focus and picks an option. Answer buttons (up to five) are laid out like the Flipper's
direction pad, the most likely in the centre, so one press of that key answers: on "How many spoons of
sugar would you like?" OK says "One", left "None", right "Two", up "Three", down "Four". Those five come
from built-in rules, not from the tuned model: the model gives yes/no, choices or "open", and for an open
question about an amount, a time or a feeling the rules add options of kind `scale` (the pages label them
so). The model's score does not cover them; on the test set they appear on 10 of the 96 open questions,
judged by an AI agent as 7 helpful, 1 harmless and 2 wrong ("good / okay / great" for "how is the pain
today compared to yesterday", "now / later" for "what time does this bus reach the airport";
`eval/buttons_scale_check.py`). Details: [docs/remote.md](docs/remote.md), section 1b. A quick row is always
there: Yes, No, Thanks, One moment ("One moment, please."), Not that ("Sorry, that is not what I meant.")
and Say again: one tap holds the turn, takes back a wrong sentence, or asks the other person to repeat.
One moment and Say again leave the letters, the suggestions and the buttons where they are (`QUICK_KEEP` in
`oneletter/state.py`), so the user holds the turn and goes on typing.

**Answer tree (optional, `[tree] enabled = true`, off by default).** The five keys reach up to 21 answers
within two presses. Level one keeps the question's own answers where they are (Yes in the centre, No on the
right) and fills every free position with a category, drawn dashed with a ">" ("Yes >", "No >", "Answers >",
"Needs >"); one press opens it and says nothing, the second press says one of its five phrases, and Back
returns. With nothing to answer the pad is a phrase board: the centre is the most likely thing to say (what
the user said last time the same words were heard, else "Okay" or "Let me think") and the four directions
are categories. "How many ...?" gets a counter: left and right change the number, OK says "Two, please.".
The phrases are one editable file, `oneletter/answer_tree.toml`. With `fuller = true` the base model, with
the tuned adapter switched off for that one request, writes fuller "Yes, ..." and "No, ..." answers for the
question in the background; each is checked strictly, the file's phrases stay when it is late or fails, and
the pages say these answers were written by the untouched model and are not measured. Nothing about the
tree has been measured. Details: [docs/remote.md](docs/remote.md), section 1c.

A new question that arrives while letters are typed re-forms the suggestions for it, with no new key.

More detail: [docs/architecture.md](docs/architecture.md). How to check every claim:
[docs/EVALUATION.md](docs/EVALUATION.md).

## What runs where

| Device | What runs on it |
|---|---|
| Laptop, GPU (Radeon RX 7700S, Vulkan) | The tuned 4B sentence model (llama.cpp, port 8083), the tuned 0.8B answer-buttons model (llama.cpp, port 8082), speech recognition (whisper.cpp with Whisper small.en, port 8085) |
| Laptop, CPU | The hub (Python, aiohttp), the voice (Gradium Phonon), the phrase store, the stage page in a browser; optionally the tuned 2B on llama.cpp (port 8081), an alternative sentence model you switch to by hand (set `[sentence] base_url` to port 8081; there is no automatic failover) |
| Phone | A web page served by the laptop: the keyboard, the suggestions, tap-to-correct, the answer buttons, the quick row. No app to install, no model on the phone in this version |
| Even Realities G1 glasses, on Glassly's custom firmware | The display and a second selector: they draw the scene the laptop sends (text and boxes on a 640 x 200 canvas) and report temple taps over Bluetooth LE |
| Flipper Zero | Its stock Bluetooth remote app, which acts as a keyboard with arrows, OK and back |

The microphone is muted while the voice plays, so the app does not hear itself (`oneletter/hub.py`), and the
listener cuts utterances against an adaptive noise floor that follows the room (`oneletter/stt.py`).
Whisper's non-speech tags (`[BLANK_AUDIO]`, `(music)`) are removed, and the lines it invents for a quiet
utterance ("Thank you.", "Thanks for watching") are dropped before they become a heard question
(`oneletter/stt.py`, `filter_transcript`). The
stage page shows a 640 x 200 mirror of the glasses and the measured delays, from heard to buttons. The
"Local only" badge on the stage ("Local" on the phone) is green when every model address in the config is on
this machine (loopback); it does not check the speech and voice commands, and it is not a network monitor. `tools/record_session.py`
saves a running session's state stream as a replayable JSON-lines log.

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

The untouched scores come from the same platform jobs as the tuned ones: the platform scores the untouched
base model on the test set before it tunes it. They are exported unchanged, with the job ids, in
`models/initials-expand/platform/metrics.json` and `models/quick-replies/platform/metrics.json` (untouched
4B: 13 of 198 rows; untouched 0.8B answer buttons: 74 of 346). The platform publishes the per-row answers
of the tuned models and of the evaluations, which are in the same folders
(`predictions_*.jsonl`; `tests/test_model_scores.py` recounts every tuned, teacher and Gemini score and the
by-situation splits above from them), but not those of the untouched models. The untouched models were scored
there without the app's grammar.

So the untouched models were also run on the laptop, asked the way the app asks (prompt, grammar, thinking
off), with per-row answers saved.
The running llama.cpp servers switch the tuned adapter off for a single request (`"lora": [{"id": 0,
"scale": 0}]`), so the untouched model is the same base file, prompt and chat template, and only the adapter
differs (`eval/sentence_baselines.py`, `eval/buttons_score.py --lora-scale 0`; greedy, thinking off, one
request at a time, at most 40 tokens per answer where the app allows 84). The adapter really was off: the
untouched answers differ from the tuned ones in 172 of the 198 rows (182 without the grammar, 161 with the
examples), and the untouched 0.8B's raw answers differ from the tuned 0.8B's in 265 of 346:

| Sentences, 198 rows, on the laptop GPU | Exact | What it shows |
|---|---|---|
| Untouched 4B, contract prompt, no grammar | 6.6% (13) | the same count as the platform's untouched score (13 of 198; its rows are not published, so they cannot be compared) |
| Untouched 4B with the app's grammar | 12.1% (24) | what the grammar alone is worth: +5.6 points |
| Untouched 4B with the grammar and four worked examples from the training file (`eval/fewshot_initials-expand.json`) | 17.2% (34) | the stronger untouched baseline; a second set of four gives 13.6% (27) |
| Tuned 4B, the same script and grammar | 53.0% (105) | 40.9 points over the untouched model with the grammar, 35.9 over the few-shot one |

The worked examples close 5.1 of the 40.9 points between the untouched model with the grammar and the tuned
one (about an eighth); 35.9 points remain. 16 of the 198 untouched answers with the grammar (11 with the
examples) are run-on text with fewer words than letters typed (the answer stopped before the grammar finished); they count as wrong. The examples are training rows in the training format,
chosen by a fixed rule (the file says which and why), none within one word of a test answer or input. For
the answer buttons the untouched 0.8B run the same way gets 23.4% exact (81 of 346; 41.9% with the rules for
its 68 unusable answers), against 94.5% tuned (`eval/results/buttons_qr-0.8b-untouched-vulkan.md`).

**What hearing the other person is worth.** The same tuned 4B on the same rows, once as they are and once with
every heard line replaced by `(nothing)`: on the 137 rows where the other person said something, 63.5% exact
with the heard line and 18.2% without it (87 against 25), 45.3 points; on all 198 rows 53.0% against 21.7%
(`eval/results/sentences_4b-tuned-vulkan_app-grammar_heard-nothing.md`).

**Same letters, different question.** 30 minimal pairs (`models/initials-expand/context_pairs.jsonl`): the
same typed letters after two different heard lines, with two different wanted sentences ("t b b": "the black
boots" after "Which shoes are you wearing tonight?", "the brown beagle" after "Which dog is yours?"). They were
written by an AI coding agent for this check, not by the teacher and not by people; the letters are computed
from the sentences by code, and none of the 60 sentences is a training answer (22 are within one word of one,
as short sentences often are). Scored as a set on the first guess: the tuned 4B gets both right in 4 pairs,
one in 18, neither in 8 (26 of 60 sentences), and writes a different sentence for the two heard lines in 27
of 30; the untouched 4B with the grammar gets both right in 2, one in 7, neither in 21 (11 of 60)
(`eval/context_check.py`, `eval/results/context_pairs_4b-tuned-vulkan.md`). Exact match is strict here:
"the brown boots" for "the black boots" counts as wrong.

On the laptop GPU (llama.cpp Vulkan, Q6_K base plus the tuned LoRA, greedy, with the app's grammar) the
greedy check script got 105 of the 198 rows exact, 53.0%; the platform's own predictions for the same model,
scored by the same script, got 102, 51.5% (`python3 models/runtime/check.py --url http://127.0.0.1:8083/v1
--rows 198 --grammar`, saved as `eval/results/check_4b-q6k-lora-vulkan_greedy-grammar.json`). That script
sends one greedy request per row; the app's own suggestion path (below) puts the right sentence first in 101
rows, 51.0%. Comparing the two saved runs row by row, 4 rows were right with the greedy script but not in the
app's first place, and none the other way round; in 3 of the 4 the right sentence was the app's second.

Answer buttons were scored on a test set of 346 reviewed rows. The score is an exact match of the whole JSON
answer: the kind of answer and every option. The students were trained on 4,000 rows.

| Model | Untouched | Tuned |
|---|---|---|
| Qwen3.5-0.8B, 3 epochs (the one the app is set up for) | 21.4% | **94.8%** |
| Qwen3.5-0.8B, 5 epochs | 22.0% | 94.5% |
| Qwen3.5-2B, 3 epochs | 35.0% | 94.2% |
| Teacher, zai.glm-5.3-low-thinking | | 92.5% (two runs) |
| Gemini 3.8 Flash | | 90.2% |

Tuning lifts the 0.8B by 73.4 points on the platform, and all three tuned students score above the teacher
and Gemini 3.8 Flash. The untouched 0.8B often fails the JSON format, so that lift says little about what
the model adds in the app; the practical comparison is with the app's own fallback below (+11.6 points).

On the laptop, the tuned 0.8B (3 epochs) ran in llama.cpp's Vulkan build on port 8082 with the built-in rules
covering its 2 unusable answers. On the same 346 rows it got 94.8% exact, at 0.144 s per request (median)
(`eval/results/buttons_qr-0.8b-tuned-vulkan.md`). The app uses it only when it is served and `[buttons]`
points at it with `enabled = true` (setup step 3), as `config.example.toml` does. For comparison, an
untouched and larger qwen3.5:4b (served by Ollama for that one run only; the app does not use Ollama) scored
82.1% alone and 83.2% with the rules (`eval/results/buttons_qwen3.5-4b.md`). Whenever no model answers, the
built-in rules alone are the fallback: 83.2% with the current rules (`eval/results/buttons_rules.md`; the
rules were corrected after reading their mistakes on this test set, so that number is optimistic). So what the
tuned 0.8B adds over the app without it is 11.6 points (328 against 288 of 346 rows), and the same 11.6 points
over the untouched qwen3.5:4b with the rules (83.2%); the 73.4 points above are the platform's definition of lift, against the
untouched 0.8B with no help. See `models/README.md`.

All of these score the model's contract: yes/no, choice or open, and the options. Since the five-way answer
pad (29 November) the app adds options from rules (kind `scale`) when the model says "open" to a question
about an amount, a time or a feeling. That runs after the model, so its score cannot move: recounted from the
saved answers with the current code, 327 of 346 alone and 328 with the rules, as before
(`eval/buttons_scale_check.py`, no model). The rules add options on 10 of the 96 rows labelled open and on no
row labelled yes/no or choice (the rules without a model: the same 10 rows), so what the app shows equals
the label in 318 rows and carries scale options in 10 (the other 18 are the model's own misses). The test set labels open questions with no options,
so those 10 are judged instead of scored: by an AI coding agent reading each question, 7 helpful (how are
you feeling, how was your weekend, when to run the bath), 1 harmless (the weather) and 2 wrong (pain
compared to yesterday, when a bus arrives); every row and the reason are in
`eval/results/buttons_scale_qr-0.8b-tuned-vulkan.md`. The rules also miss two open questions where their
lists would fit ("How, uh, how are you feeling this morning, love?" stops at the first "how").

Even the large cloud model gets the exact sentence on the first guess only about half the time on this
test set (52.0%). That is why the app shows up to three suggestions and lets the user correct one word with
a tap.

Measured on the laptop through the app's own suggestion path with the tuned 4B on the GPU, as the app runs it
(a greedy request plus one request with six samples; the fill request when fewer than three sentences came
back; empty phrase store), on the 198 rows with
`uv run python eval/local_score.py --base-url http://127.0.0.1:8083/v1 --concurrency 1 --sampling greedy+n --fill --label 4b-q6k-lora-vulkan_final`
(`eval/results/local_score_4b-q6k-lora-vulkan_final.md`; an earlier run with the same settings,
`..._greedy-n_fill.md`, got 51.0% and 62.6%):

| Tuned 4B on the laptop | Rows | Exact, first suggestion | Exact, among those shown (up to three) |
|---|---|---|---|
| All | 198 | 51.0% | 62.1% |
| The other person spoke first | 137 | 61.3% | 68.6% |
| The user starts | 61 | 27.9% | 47.5% |
| Letters only | 149 | 47.0% | 59.7% |
| With whole words | 49 | 63.3% | 69.4% |

Three suggestions were shown in 63 rows, two in 39 and one in 96 (the samples agreed, even after the fill
request). The run raised the engine's time limits to 20 s so that a queue on the server would not cut rows
short; the app gives a round 1.5 s. 66 of the 198 rows took longer than that (median 0.946 s to the first
list, 1.332 s to the full round), and 8 of the 123 hits were in the second or third place of such a row, so
62.1% is an upper bound for what the app shows in time. `--app-budget` keeps the app's limits; that run has
not been made yet.

The simulated careful user described below, with the same 4B settings
(`uv run python eval/keypress_sim.py --test models/initials-expand/test.jsonl --sampling greedy+n --fill`,
`eval/results/keypress_sim_4b-q6k-lora-vulkan_final.md`), needed 11.0 presses and taps per sentence where
typing in full takes 26.2 characters: 58.2% fewer. 61.6% of sentences were right at first look, 17.7% were
fixed by taps only, 20.7% needed at least one word typed in full during the correction, and none had to be
typed in full. When the other person spoke first: 9.9 presses, 61.2% saved.

Typing in full is a weak baseline: phone keyboards complete words. `eval/wordcomplete_baseline.py` plays the
same sentences on a keyboard that offers three words after every letter, ranked by how often they follow the
previous word in the training answers (no model, and the heard sentence is not used;
`eval/results/wordcomplete_baseline.md`). It needs 11.1 presses per sentence, 57.6% fewer than typing in
full, against 11.0 for the tuned 4B. Iota needs fewer presses when the other person spoke first (9.9
against 10.8) and more when the user starts (13.4 against 11.9). The keyboard's counts come from the same
in-domain training sentences, which favours it; a keyboard's general English counts would do worse here, but
that was not measured.

Presses are not the only cost. With word completion the user must look at the suggestion bar at least once
per word to see whether the wanted word is offered; with Iota the letters can be typed without looking,
then one look at the suggestions, plus one per correction. Counted from the same saved rows
(`eval/looks_count.py`, `eval/results/looks_count.md`, a simulation): 1.59 looks per sentence with Iota
(2.18 if each correction counts twice: the alternatives, then the re-formed sentences) against at least 5.65
with word completion (one per word: this is the sentences' word count, a rule, not a simulated user); 1.45 against 5.53 when the other person spoke first, 1.90 against 5.90 when the user
starts. Iota needed fewer looks in 189 of the 198 sentences.

Earlier (28 November, before the app moved to the 4B on the GPU), with the tuned 2B, 8-bit, on the CPU (one greedy and six
sampled answers per round, each forced by a grammar to fit the typed letters; empty phrase store), on the
same 198 rows with `uv run python eval/local_score.py` (`eval/results/local_score_2b-q8-lora.md`):

| Tuned 2B on the laptop | Rows | Exact, first suggestion | Exact, among those shown (up to three) |
|---|---|---|---|
| All | 198 | 47.0% | 55.1% |
| The other person spoke first | 137 | 51.1% | 58.4% |
| The user starts | 61 | 37.7% | 47.5% |
| Letters only | 149 | 39.6% | 50.3% |
| With whole words | 49 | 69.4% | 69.4% |

With that 2B, a simulated careful user (`uv run python eval/keypress_sim.py`, `eval/results/keypress_sim_2b-q8-lora.md`)
types the letters, takes the exact sentence if it is among the suggestions, otherwise taps the first wrong
word of the top suggestion and picks the right word from the alternatives or types it in full. On the 198
rows it needed 10.9 presses and taps per sentence where typing the sentence in full takes 26.2 characters:
58.5% fewer. 55.1% of sentences were right at first look, 21.7% were fixed by taps only, 22.2% needed a word
typed in full, 1.0% were typed in full.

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
  the form it was trained on. Four generation runs and two smoke runs gave 11,396 rows; `fix_rows.py` kept
  10,224 different (heard line, answer) pairs and wrote 19,907 training rows (each pair as letters only, and
  answers of four or more words once more with one or two words typed in full). Every count, the rows it
  dropped and the SHA-256 of the result are in `models/initials-expand/data_provenance.json`. The training
  files are not published in this repo.
- **The test set** was written by the same teacher and reviewed by hand: 279 rows were read, 198 kept. No test
  sentence appears in the training data as such: `eval/leakage_check.py` found 0 of the 198 test answers
  among the 19,907 training answers, and 6 test inputs that also occur in training, each with a different
  answer. Near copies are common, though: 72 test answers are within one word of a training answer ("could
  you help me get up" in test, "can you help me get up" in training), 15 of them under the same Typed line.
  Without those 72 rows the greedy laptop score is 45.2% (57 of 126), without the 15 it is 53.0% (97 of 183)
  (`eval/results/leakage_initials-expand.json`; the answer buttons in `eval/results/leakage_quick-replies.json`).
- **The students** are Qwen3.5 models of 0.8, 2 and 4 billion parameters, tuned for 5 epochs on 19,907 rows.
  The tuned 4B is the most accurate (51.5%, one row of 198 below Gemini 3.8 Flash's 52.0%) and is the one the app uses, on the
  laptop GPU; the tuned 2B can run on the CPU instead (`[sentence] base_url` on port 8081, set by hand). The
  platform's own record of each shipped model's training settings is in
  `models/initials-expand/platform/config_tuned-qwen3.5-4b_6c3bc265.yaml` and
  `models/quick-replies/platform/config_tuned-qwen3.5-0.8b-e3_fae7eb3c.yaml` (`config.yaml` next to them is
  the configuration the data was generated with).
- **Answer buttons** are a second task (`Heard:` in, a small JSON object with the kind of answer and the
  options out). Qwen3.5 students of 0.8 and 2 billion parameters were tuned on 4,000 rows for 3 or 5
  epochs. All of them reach 94.2% to 94.8% exact, above the teacher (92.5%).
- **What we tried on submission day (not in the app).** Fourteen more trainings, all scored on the platform
  and listed in `models/README.md` with their ids. More data is what moved the score: one epoch on 47,190 rows
  (round 1's rows less the 40 whose answer is in the short-answer test, 8,277 short-answer rows and 19,046
  new general rows) gave 58.1% on the same 198 rows (B3,
  `5c33b67a`), against 51.5% for the app's model; the learning rate, the LoRA rank, the batch size and another
  4B student did not (49.0% to 52.5% against a control at 51.0%; Qwen3-4B-Instruct-2507 47.5%). The same
  recipe with a second random seed scored 55.1% (`0994a87a`), so the recipe is worth 55 to 58% and the gain
  over the app's 51.5% model is 4 to 7 points. The untouched
  4B's own platform score moved between 4.5% and 8.1% across these jobs. On a second, short-answer test (255
  rows, `models/initials-expand/test_short_v1.jsonl`) the app's model gets 41.2% (teacher 46.7%, Gemini 3.8
  Flash 61.2%, untouched 4B 5.1%) and the round 2 4B 69.0%. B3 also scores higher on this laptop (56.6%
  against 53.0% greedy; short answers 67.5% against 41.6%), but it changed three lines of the demo
  conversation, so the app keeps round 1's model and every other number here is that model's.

### How small can it go

Smaller students, 2 billion parameters and below, tuned on the same 47,190 rows as B3 (same contract, learning
rate 2e-4, batch 16, default LoRA) and scored by the platform on the same 198 rows, exact sentence on the
first guess. They were trained in the last hour before the deadline and are not in the app. Only finished
runs are listed; one Qwen3.5-0.8B run (4 epochs) was still training.

| Student | Parameters | Epochs | Untouched | Tuned | Training id |
|---|---|---|---|---|---|
| Qwen3.5-4B (B3, for reference) | 4B | 1 | 4.5% | 58.1% (115 of 198) | `5c33b67a` |
| Qwen3.5-2B | 2B | 1 | 0.5% | 48.0% (95 of 198) | `a272d6c5` |
| Qwen3.5-2B | 2B | 2 | 0.5% | 48.5% (96 of 198) | `68e77276` |
| Qwen3.5-2B, second seed | 2B | 2 | 0.5% | 49.5% (98 of 198) | `190bd5e7` |
| Qwen3.5-2B | 2B | 3 | 1.0% | 48.0% (95 of 198) | `1ae0343f` |
| Qwen3-1.7B | 1.7B | 2 | 0.5% | 45.5% (90 of 198) | `53505248` |
| LFM2.5-1.2B-Instruct | 1.2B | 3 | 0.0% | 49.5% (98 of 198) | `c780ea81` |
| Qwen3.5-0.8B | 0.8B | 2 | 0.0% | 44.9% (89 of 198) | `b998a903` |
| Qwen3-0.6B | 0.6B | 4 | 0.0% | 42.9% (85 of 198) | `3633336c` |

Against the 4B, the 2B and the 1.2B lose about 9 points (about 18 of the 198 sentences), whatever the number of
epochs, while every small student still ends level with or above the teacher (44.9% and 42.9%) and far above
its untouched self.

## Setup

Each step below says how far it was checked on the build laptop (Framework 16, Arch Linux, 28 November 2026).

Needs: Linux with PipeWire (`pw-record`, `pw-play`), [uv](https://docs.astral.sh/uv/), Python 3.12 or newer,
`espeak-ng` for the fallback voice. The project was built on Python 3.14.

1. Install (checked from a clean copy: `uv sync`, then the whole test suite passes):
   ```bash
   git clone https://github.com/artiom-varvarenko/iota.git && cd iota
   uv sync                      # aiohttp, bleak, segno, plus the dev tools
   uv sync --extra remote       # optional: evdev, for reading a Bluetooth remote on the laptop
   uv run pytest -q             # the test suite
   cp config.example.toml config.toml
   ```
2. Get the models (checked, see below). `models/runtime/fetch.sh` downloads into a runtime folder outside the
   repo llama.cpp b12842 (CPU and Vulkan builds, and the source for the converter), the base models as GGUF
   (Qwen3.5-4B Q6_K, 2B and 0.8B Q8_0) with their configs, and the tuned LoRA adapters of the two models the
   app uses (4B sentences `6c3bc265`, 0.8B answer buttons `fae7eb3c`) and of the older 2B and 0.8B sentence
   models. Every public file comes from a pinned release or revision and is checked by SHA-256; every
   download resumes after a network drop. `models/runtime/convert.sh` then writes the GGUF LoRA files that
   `serve_gpu.sh` loads. **The tuned adapters are not public:** `distil slm download` serves them only to a
   signed-in distil labs account (the author's), so without one the real models cannot be rebuilt
   (`SKIP_ADAPTERS=1` fetches the public files only). Model files and llama.cpp are not in this repo. Without
   a model server the hub still runs and suggests only the user's own sentences.

   How far this was checked (29 November 2026): `fetch.sh` ran into a new runtime folder into which the large
   archives, base GGUFs and three of the adapters had been copied from the build's runtime folder; curl found
   them complete, so they were checked against the pinned SHA-256 values but not downloaded again. The
   configs and the answer-buttons adapter were downloaded fresh. `convert.sh` then wrote all four GGUF LoRA
   files, and each is byte for byte the file the laptop scores were measured with (SHA-256 in
   `models/README.md`). A run from an empty folder, downloading everything, has not been made.
3. Serve them on the GPU (checked; llama.cpp Vulkan build, every layer on the GPU, thinking off):
   ```bash
   models/runtime/serve_gpu.sh <runtime dir> 4b        # tuned 4B sentences, 127.0.0.1:8083, "initials-expand"
   models/runtime/serve_gpu.sh <runtime dir> buttons   # tuned 0.8B answer buttons, 127.0.0.1:8082, "quick-replies"
   models/runtime/serve_stt.sh <runtime dir> gpu       # whisper.cpp server with Whisper small.en, 127.0.0.1:8085
   ```
   `config.example.toml` uses all three. `DEVICE=Vulkan1` (the default) picks the second GPU; list them with
   `llama-server --list-devices`. The two model servers took 5.3 of 8.2 GB of graphics memory, the
   recogniser about 0.7 GB (read from the graphics driver; not saved as a file). The tuned 2B on the CPU
   (`models/runtime/serve.sh`, port 8081) is an alternative sentence model: set `[sentence] base_url` to
   `http://127.0.0.1:8081/v1` to use it. The hub does not switch to it by itself; when the sentence server
   does not answer, it offers only the user's own sentences. The built-in rules are the fallback for the
   buttons, and `[buttons] enabled = false` uses the rules alone. See `models/README.md`.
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
   other than the laptop itself gets a 403 without it. The token is kept in
   `~/.local/state/oneletter/pairing-token` (readable by you only), so a paired phone keeps working after a
   restart; `--new-pairing` makes a new one. `/stage?demo=1` and `/?demo=1` play a scripted demo
   with no model.
7. Listening (checked on synthetic speech clips, not yet on a live voice). Set `[stt] enabled = true` in
   `config.toml`, or use the microphone toggle on the phone. With the recogniser server from step 3
   (`[stt] server`, default `http://127.0.0.1:8085`; only addresses on this laptop are accepted) the model
   stays loaded and recognition starts after 0.3 s of silence, during the wait. When the server does not
   answer, the per-utterance command in `[stt] transcribe` is used (default: Whisper large-v3-turbo through
   Voxtype's `voxtype-vulkan transcribe`; any command that takes a 16 kHz mono WAV and prints the text
   works). `uv run python tools/listen_check.py --help` explains how to pick the microphone and tests it.
8. The glasses (checked: the hub connected to both arms of the build pair and the firmware acknowledged
   every scene; in that run the glasses were not worn, so nobody looked at the lens). For a pair on Glassly's custom firmware
   (G1CFW, which is what the build pair runs), set `[glasses] driver = "g1cfw"` and `channel` (the number
   in the arm names `Even G1_<channel>_L_...`; needed when another pair is in range). **The laptop must be
   bonded:** the firmware asks for pairing five seconds after a connection and hangs up without it. The
   driver and `tools/glasses_cfw_check.py` call bleak's `pair()` after connecting (no PIN; it returns at
   once when already bonded). The firmware keeps one host, so pairing the laptop removes the phone's bond
   and the phone app must pair again afterwards. Run `uv run python tools/glasses_cfw_check.py` once with
   the glasses worn. See [docs/glasses-glassly.md](docs/glasses-glassly.md).

   | Temple gesture | What it does |
   |---|---|
   | Right arm, single tap | `ok`: say or pick the highlighted option |
   | Left arm, single tap | `right`: next option |
   | Double tap, either arm | `back` (on the answers with nothing typed: to the quick replies) |
   | Triple tap, either arm | `down`: next row |

   The taps stay navigation on the five-way answers: the highlight walks them in their order (centre, left,
   right, up, down) and the right tap says the highlighted one.

   The stock screens do not draw on that firmware, so
   the `g1` driver and `tools/glasses_check.py` show nothing there. For a pair on the stock Even Realities
   firmware (untested), set `[glasses] driver = "g1"` and run `uv run python tools/glasses_check.py` with
   the phone's Bluetooth off. Without glasses, the `sim` driver mirrors the display on the stage page. See
   `docs/hardware.md`.
9. The remote (not yet tried on a real Flipper Zero). Start Apps > Bluetooth > Remote on the Flipper Zero
   and pair it with the phone or the laptop. It acts as a keyboard, and both pages turn arrow keys,
   Enter/Space and Backspace/Escape into actions, so no extra software is needed.

   | Remote key | Five-way answers on screen, nothing typed | Anywhere else |
   |---|---|---|
   | OK | says the centre answer (the most likely) | says the highlighted item |
   | Left, right, up, down | says the answer in that position (an empty one does nothing) | moves the highlight |
   | Back | moves the highlight to the quick replies | undoes the last letter, or closes the word choices |

   A second press within 0.5 s of an answer is ignored, so a bouncing key never answers twice. To read it on the
   laptop when no page has the keyboard focus, set `[remote] evdev_name` to its full device name
   (`Control <name>`); this needs `uv sync --extra remote` and read access to the input device.
   `uv run python tools/remote_check.py --list` tests it. See `docs/remote.md`.
10. Before a demo, `uv run python tools/preflight.py` checks the models, recogniser, voice, hub, phone link,
    glasses, phrase store, firewall, internet route and battery, read-only and within ten seconds (OK, WARN
    or FAIL, each with a fix). The hotspot steps and the USB fallback (`adb reverse tcp:8765 tcp:8765`) are
    in `docs/hardware.md`, "Before a demo".

## External tools and APIs

| Tool or API | Used for | At run time? |
|---|---|---|
| distil labs platform | Writing training data with the teacher model, evaluating the teacher and the untouched students, tuning the students, hosting the trained models for download | No |
| distil labs command line tool (`distil`) | Uploading the task and data, starting trainings and evaluations, downloading the tuned model | No |
| Google Gemini 3.8 Flash | The large cloud model in the score table, run as a teacher evaluation on the distil labs platform. Not used by the app | No |
| llama.cpp (`llama-server`, `convert_lora_to_gguf.py`) | Converting the tuned adapter to GGUF and serving it on 127.0.0.1 with an OpenAI-compatible API; the hub uses its `grammar` field (GBNF) to force one word per typed letter | Yes |
| whisper.cpp (`whisper-server`, MIT) with OpenAI's Whisper small.en model | Turning what the other person said into text, on the laptop GPU, with the model kept loaded (`models/runtime/serve_stt.sh`) | Yes |
| Whisper large-v3-turbo through Voxtype (`voxtype-vulkan transcribe`) | The fallback recogniser, started once per utterance. Replaceable by any local command | Yes, when the server is not running |
| PipeWire (`pw-record`, `pw-play`) | Recording from the microphone and playing the voice | Yes |
| espeak-ng | The fallback voice, always available | Yes |
| Piper | Optional, more natural local voice, if installed | Yes |
| Gradium Phonon (`phonon-31m-en` through the `ptts` runtime) | The voice, on the laptop CPU, offline; installed by `tools/setup_phonon.sh` | Yes |
| Ollama with the untouched `qwen3.5:4b` | Only an earlier comparison run for the answer buttons (`eval/results/buttons_qwen3.5-4b.md`); the app does not call it | No |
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

**Live translation (optional, off by default).** With `[translate] other = "de"` the other person can speak
German: Whisper's multilingual small model, in a second whisper.cpp server, turns their speech into English
text, which the app uses exactly as before; the user answers in English, and the chosen sentence is
translated by the untouched Qwen3.5-4B (the sentence server with the tuned adapter switched off for that
request) and spoken with espeak-ng's German voice (or Gradium's `phonon-40m-de`, CC BY-NC 4.0, not bundled).
When a translation fails its checks or is late, the English is spoken. None of this is the tuned model and no
score covers it; hearing was measured only on synthetic German speech on the CPU, a translated reply took
4.256 s (median of 10) on the busy sentence server and slowed the suggestions sent next to it, and nobody
has judged the texts. See [docs/translation.md](docs/translation.md).

## Hardware used

- Framework 16 laptop with a Radeon RX 7700S GPU: runs everything.
- Even Realities G1 glasses: the display in the user's view.
- Flipper Zero: the hand-held selector.
- Android phone: the keyboard, through its browser.

## Speed, measured on this laptop

Measured on 29 November 2026 through the running hub (tuned 4B and 0.8B on the GPU, Phonon voice with a
silent play command, the Glassly glasses connected on both arms but not worn, so the firmware reported the
panel off), with `uv run python tools/demo_drive.py --port 8771 --timing 10 --json <file>`: the scripted
conversation played ten times, median and slowest of what the hub wrote into `state.timing`. The last row is
`tools/demo_drive.py --watch 150` while the listener was fed three synthetic questions from a file at
real-time speed (a capture command instead of the microphone). All values: [`eval/results/hub_timing_4b-q6k-lora-vulkan_2026-11-29.md`](eval/results/hub_timing_4b-q6k-lora-vulkan_2026-11-29.md) and its JSON.

| Step | Median | Slowest | Values | Target |
|---|---|---|---|---|
| Key press to suggestions shown (`suggest_ms`, includes the 80 ms typing pause) | 609 ms | 1071 ms | 30 | about 0.5 s |
| Tap on a word to its alternatives (`alternatives_ms`) | 668 ms | 772 ms | 10 | |
| Heard sentence to answer buttons (`buttons_ms`) | 168.5 ms | 201 ms | 20 | |
| Choice to the start of the voice (`speak_ms`, audio prepared while the options were shown; no player start-up) | 1 ms | 2 ms | 11 | under 0.2 s |
| Scene handed to the glasses until both arms acknowledged it (`glasses_ms`) | 527 ms | 941 ms | 71 | 0.15 s focus move, 0.3 s new screen |
| End of speech to answer buttons (`heard_ms`, synthetic voice fed at real-time speed, 0.5 s silence wait) | 830 ms | 892 ms | 16 | about 1 s |

The slowest suggestion round is the first of the ten runs (the others: 589 to 625 ms). A human voice through
the laptop microphone has not been timed.

The script sends its steps back to back, so a scene often waited for the one before it to be acknowledged;
`glasses_ms` above includes that wait. Measured on the glasses alone, one scene at a time
(`uv run python tools/glasses_cfw_check.py --bench 10`, see `docs/glasses-glassly.md`; printed, not saved as
a file): a focus move 149 ms
median (slowest 152 ms), a new screen 202 ms median in one run and 359 to 480 ms in others. Most of that is
the firmware's drawing time (about 190 ms for a full scene on one arm), and the second arm finishes about
0.25 s after the first because the laptop does not serve the two links in parallel.

Listening, on 12 synthetic speech clips with Whisper small.en on the GPU (printed by
`tools/listen_check.py`, not saved as a file):
the end of the audio to the transcript took 210 ms median (3.1% word errors) when the recogniser ran alone,
and 1003 ms median while the GPU was fully busy with other work. Through the listener, with recognition
started during the silence wait, the transcript was ready when the wait ended: 700 ms after the end of
speech with the default 0.7 s wait, 500 to 541 ms with a 0.5 s wait.

Model requests (`eval/speed_bench.py`, `eval/results/speed_bench_4b-q6k-lora-vulkan.json`, 24 rounds each,
medians): one round of suggestions (greedy request plus one request with `"n": 6`) 0.611 s, against 1.206 s
for seven separate requests; when fewer than three different sentences come back the app sends the fill
request too, and such a round took 1.063 s. Through the app's engine on all 198 rows
(`eval/results/local_score_4b-q6k-lora-vulkan_final.md`, one row at a time), the first list took 0.946 s and
the full round 1.332 s (medians); the fill request was sent in 150 rows. Answer buttons 0.144 s per request.
The tuned 2B on the CPU: one request 0.37 s. See `models/README.md` and `eval/README.md`.

## Not done yet

- The glasses were driven by the running app on the real pair, but not yet looked at while worn in the app
  (the partial redraws for focus moves are acknowledged by the firmware but were not seen on the lens).
  The `g1` driver (stock firmware) follows the published Even Realities protocol and is untested.
- Speed targets not met yet: a round of suggestions takes 0.611 s without the fill request and 1.063 s with
  it (target 0.5 s), and a new screen on the glasses takes 0.2 to 0.5 s on its own (target 0.3 s). The
  end-of-speech-to-buttons time has not been measured with a microphone.
- The Flipper Zero has not been tried on the real device.
- Listening has been checked on synthetic speech clips only, not yet on a live voice in a room.
- The phone page has been checked in a desktop browser only, not yet on the phone.
- The untouched baselines on the laptop are greedy first guesses only; the untouched model was not put
  through the app's suggestion engine (three suggestions, corrections), and the minimal pairs were written by
  an AI agent, not by people.
- The tuned adapters can only be downloaded with the author's distil labs account; they are not published
  anywhere else yet.
- No test set written by people: both test sets come from the same teacher as the training data, and 72 of
  the 198 sentence test answers are within one word of a training answer.
- The app-path scores were measured with the time limits raised to 20 s; a run under the app's own 1.5 s
  limit (`--app-budget`) has not been made.
- The hub's end-to-end timings were measured with the glasses in their case (panel off) and a synthetic voice
  fed from a file; a human speaker through the microphone has not been timed.
- The scale options on open questions are judged by an AI agent on the test set's 10 rows, not scored; no
  test set labels them. The phrase-store replay uses the saved suggestions (the top three), so the engine's
  check against the model's whole ranked list is approximated; `eval/phrase_day.py --ask` asks the model
  for the full lists.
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
