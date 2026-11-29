# Key presses with word completion (no model)

- Test set: `test.jsonl`, 198 rows
- Keyboard: 3 word suggestions, bigram then unigram counts from 10224 training answers (each heard line and answer once; 2702 different words); the heard sentence is not used

| Group | Rows | Presses | Full typing | Saved | Words entered by a tap |
|---|---|---|---|---|---|
| **overall** | 198 | 11.1 | 26.2 | 57.6% | 97.5% |
| other spoke first | 137 | 10.8 | 25.5 | 57.5% | 97.6% |
| user starts | 61 | 11.9 | 28.0 | 57.7% | 97.2% |
| letters only | 149 | 10.8 | 25.3 | 57.2% | 97.3% |
| with whole words | 49 | 12.0 | 29.0 | 58.5% | 98.0% |
| 2-4 words | 45 | 7.2 | 15.2 | 52.9% | 96.4% |
| 5-6 words | 85 | 10.1 | 25.8 | 60.9% | 98.3% |
| 7-9 words | 68 | 15.1 | 34.2 | 55.9% | 97.1% |

Presses and full typing are per sentence. Saved = 1 - presses / characters of the sentences typed in full (spaces included). No press to speak the sentence is counted here; keypress_sim.py counts one.
