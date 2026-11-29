# Answer buttons: the model's score and the scale options the app adds

- Test set: `models/quick-replies/test.jsonl`, 346 rows (96 labelled open)
- Model answers: `eval/results/buttons_qr-0.8b-tuned-vulkan.json` (the saved raw answers, parsed by `oneletter.engine.parse_buttons`)
- Command: `python eval/buttons_scale_check.py`

| | Rows |
|---|---|
| Tuned 0.8B alone, exact on its contract (kind and options) | 327 of 346 |
| The same with the rules where its answer is unusable | 328 of 346 |
| Rows where the app adds scale options to an "open" answer | 10 of 346 |
| ... of those, labelled open in the test set | 10 of 96 |
| ... labelled yes_no or choice | 0 |
| Rows where the app's buttons equal the label exactly | 318 of 346 |
| Rules alone (no model): rows with scale options added | 10 (the same rows: yes) |

Judgement of the 10 rows: **7 helpful, 1 harmless, 2 wrong**. Judged by an AI coding agent (Claude), by reading each question and the options the rules add; not people, and not a model run.

- helpful: at least one option is a natural answer to this question, and saying any of them would not mislead
- harmless: the options fit only loosely; a user would probably type instead, but saying one would not mislead
- wrong: the options do not answer what was asked: a user who says one gives an answer to another question

| Row | Heard | Options added | Judgement | Why |
|---|---|---|---|---|
| 11 | how is the pain today compared to yesterday | good, okay, great, not great | wrong | it asks for a comparison (better, worse, the same); 'great' is no answer about pain |
| 21 | When do you, when do you want me to run you that bath? | in an hour, now, later, tomorrow | helpful | now, in an hour and later all answer it |
| 109 | what time does this bus reach the airport | in an hour, now, later, tomorrow | wrong | it asks for a timetable fact, not a wish; 'now', 'later' or 'tomorrow' do not answer it |
| 171 | Um, right, when do you think you'll be ready to order your main? | in an hour, now, later, tomorrow | helpful | 'now' and 'later' answer it; 'tomorrow' is out of place but would not be chosen |
| 222 | Hi Grandma, it's me — how are you feeling today? | good, okay, great, tired, not great | helpful | good, okay, tired and not great are the usual answers |
| 233 | how are you feeling this morning | good, okay, great, tired, not great | helpful | good, okay, tired and not great are the usual answers |
| 260 | so how was your weekend then | good, okay, great, not great | helpful | good, okay, great and not great all answer it |
| 302 | How is the weather looking out there today? | good, okay, great, not great | harmless | 'good' or 'not great' can answer it, but the person asking is usually the one who can see outside |
| 304 | What time do you want to head outside before the rain starts? | in an hour, now, later, tomorrow | helpful | 'now' and 'in an hour' answer it; 'tomorrow' does not fit 'before the rain starts' |
| 344 | how was your weekend | good, okay, great, not great | helpful | good, okay, great and not great all answer it |

Open questions the rules leave without options although their lists would fit (same judge):
- "How, uh, how are you feeling this morning, love?": the same question as two helpful rows; the rules stop at the first 'how' ('how uh') and add nothing
- "how did you find that new album I sent you": 'how did you find' asks for a verdict like 'how was', and the verdict options would fit

The model's own score cannot change: the scale rules run after it, only on an "open" answer. The test set labels every open question with no options, so a row with scale options no longer equals its label. That is a change in what the app shows, not a model error, so it is judged above.
