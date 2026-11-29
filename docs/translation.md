# Live translation (optional, off by default)

The other person speaks another language, for example German. The user reads what they said in English, on
the phone, the glasses and the stage, and answers in English exactly as always (letters, suggestions, answer
buttons, quick replies). The laptop says the chosen answer in the other person's language.

It is off unless `[translate] other` names a language. Off, nothing in the app behaves differently, no extra
model is asked or loaded, and the state the pages get has no `translation` field (`tests/test_translate.py`
checks each of these).

## What does the translating

None of it is the tuned model, and no score in this repo covers any of it.

| Step | What does it | Where |
|---|---|---|
| Hearing: their speech to English text | OpenAI's Whisper, **multilingual** `small` (`ggml-small.bin`), through its own translate task, in a second whisper.cpp server (`whisper-server`, port 8086). A second request to the same server keeps their own words for the stage | `oneletter/stt.py` (form fields), `models/runtime/serve_stt.sh` |
| Answering: the chosen English sentence to their language | The **untouched** Qwen3.5-4B base: the same sentence server as the suggestions (port 8083), with the tuned adapter switched off for that one request (llama.cpp's `"lora": [{"id": 0, "scale": 0}]`), a short strict prompt, temperature 0, thinking off, at most 80 tokens | `oneletter/translate.py` |
| Speaking: the translation aloud | espeak-ng's voice for that language (default). Gradium Phonon `phonon-40m-de` if installed (see below) | `oneletter/translate.py` (`make_voice`) |

Every answer of the base model is checked before it is used: one line, no more sentences than the English,
not much longer than the English, every letter in the language's script (Latin for German), and not the
English sent back. When a translation fails a check, the server does not answer, or it is not ready in
`timeout` seconds (2.0), the English sentence is spoken with the user's own voice. The stage then shows
"(said in English)" under it.

The options on screen (answer buttons, suggestions, quick replies) are translated ahead, one at a time, in
the background, by the same task that prepares their audio ahead (`Hub._prepare_soon`); showing the options
never waits for it. A translation nobody waits for any more (the options changed) is cancelled.

## What the screens show

- Stage: a label "translation on: German" in the header; under "They said" the other person's own words; in
  the conversation, under each line, the other language (what they said, or what the laptop said).
- Phone: the same label beside "They said"; everything else in English.
- Glasses: English only, unchanged.

## Switch it on

1. The multilingual recogniser (about 488 MB, `ggml-small.bin`), next to the English one:
   `curl -L -C - -o runtime/stt/models/ggml-small.bin https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-small.bin`
2. Start it on port 8086. On the CPU (no graphics memory):
   `PORT=8086 MODEL=ggml-small.bin LANGUAGE=de TRANSLATE=1 models/runtime/serve_stt.sh runtime cpu`
   On the graphics card replace `cpu` with `gpu`. With translation on, the English recogniser on 8085 is not
   used, so it can be stopped first to make room; how much graphics memory the multilingual model takes was
   not measured.
3. In the config:

   ```toml
   [translate]
   other = "de"
   ```

4. Restart the hub. The sentence server needs no change.

Optional, a more natural German voice: Gradium's `phonon-40m-de`. It is published under **CC BY-NC 4.0**
(non-commercial use only), unlike the Apache-2.0 English `phonon-31m-en`, and it is gated on Hugging Face:
an account must accept its terms on the model page, then
`HF_TOKEN=... tools/setup_phonon_lang.sh de` downloads it and writes `runtime/tts/bin/oneletter-phonon-de`;
set `[translate] voice = "phonon"`. It is not bundled with this repo and was not installed or tried here.

Without a microphone, a line typed into the stage's "What the other person said" field is taken as English;
only speech goes through Whisper.

## Measured

Hearing, through the app's own listener code, on the CPU (no graphics card, 4 threads), ten German
questions spoken by espeak-ng's German voice (synthetic speech, not a person), judged by nobody: the files
hold every text beside an English reference written by hand.

| Model | Median time to the English text | File |
|---|---|---|
| `ggml-small-q5_1.bin` (190 MB) | 0.946 s | [`eval/results/translate_hear_small-q5_1-cpu.md`](../eval/results/translate_hear_small-q5_1-cpu.md) |
| `ggml-small.bin` (488 MB) | 0.667 s | [`eval/results/translate_hear_small-f16-cpu.md`](../eval/results/translate_hear_small-f16-cpu.md) |
| `ggml-medium-q5_0.bin` (539 MB) | 2.893 s | [`eval/results/translate_hear_medium-q5_0-cpu.md`](../eval/results/translate_hear_medium-q5_0-cpu.md) |

Read by the AI agent that built this (not a score, and no person checked it): on this synthetic voice the
English kept the question's meaning for 4 of the 10 with `ggml-small.bin` and for 7 of the 10 with
`ggml-medium-q5_0.bin`; the misses can be badly wrong ("Tut dir der Rücken noch weh?" became "Do you still
want to kill them?" with small). The app uses small by default because it fits where the English recogniser
runs now; medium is the better choice if its time on the graphics card and its memory turn out to fit
(neither measured).

Answering, on the running sentence server (RX 7700S, Vulkan), adapter off per request, one request at a
time, ten English replies, judged by nobody (the file holds a German reference written by hand beside each):
all 10 passed the checks; median 4.256 s, longest 9.76 s per translation
([`eval/results/translate_reply_4b-untouched-vulkan.md`](../eval/results/translate_reply_4b-untouched-vulkan.md)).
That is longer than the 2.0 s a choice waits, so a sentence whose translation was not prepared ahead will
often be spoken in English.

Cost to the suggestions, same server, ten rows
([`eval/results/translate_overlap_4b-vulkan.md`](../eval/results/translate_overlap_4b-vulkan.md)): the tuned
sentence request took 1.621 s alone and 3.26 s when sent 10 ms after a translation request (medians); the
sentences were the same in all 10 rows. Both runs were made while the server was also serving the running
app, whose load was not controlled (a whole round of seven tuned sentences took 0.611 s, median, in the
earlier `eval/results/speed_bench_4b-q6k-lora-vulkan.json`), so these times are for that moment only. They say that
translations prepared ahead do slow the suggestions down.

## Not measured

- Hearing on a person's voice, through the microphone, in a room; hearing on the graphics card; how much
  graphics memory the multilingual model takes.
- Whether the German replies are correct: nobody who speaks German has judged them.
- The German voice (espeak-ng or Phonon) in use: nothing was played aloud while this was built.
- The cost to the suggestions on a quiet server (the measurement above ran next to the live app).
- End to end, from their speech to the spoken answer.
