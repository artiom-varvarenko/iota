# Key presses to say the exact sentence

- Model: `initials-expand`
- Test set: `test_v1.jsonl`, 50 rows
- Settings: base_url http://127.0.0.1:8083/v1, samples 6, temperature 0.8, timeout 20.0, concurrency 1, sampling separate, fill False, phrase_store empty
- Run at: 2026-11-29 01:28 CET

| Group | Rows | Presses | Full typing | Saved | Right at first look | Fixed by taps only | Fixed with a typed word | Typed in full |
|---|---|---|---|---|---|---|---|---|
| **overall** | 50 | 11.1 | 26.2 | 57.4% | 56.0% | 22.0% | 22.0% | 0.0% |
| other spoke first | 30 | 10.1 | 26.0 | 61.2% | 60.0% | 26.7% | 13.3% | 0.0% |
| user starts | 20 | 12.7 | 26.4 | 51.9% | 50.0% | 15.0% | 35.0% | 0.0% |
| letters only | 38 | 10.2 | 25.1 | 59.3% | 52.6% | 23.7% | 23.7% | 0.0% |
| with whole words | 12 | 14.1 | 29.6 | 52.4% | 66.7% | 16.7% | 16.7% | 0.0% |
| 2-4 words | 13 | 8.3 | 16.3 | 49.1% | 61.5% | 23.1% | 15.4% | 0.0% |
| 5-6 words | 19 | 10.7 | 25.3 | 57.6% | 52.6% | 26.3% | 21.1% | 0.0% |
| 7-9 words | 18 | 13.6 | 34.2 | 60.2% | 55.6% | 16.7% | 27.8% | 0.0% |

Presses and full typing are per sentence. Saved = 1 - presses / characters of the sentences typed in full (spaces included). Right at first look: the exact sentence was among the first three suggestions. Fixed by taps only: reached by tapping wrong words and picking alternatives, with no word typed in full. Fixed with a typed word: at least one word had to be typed in full (its letters, the word key and a submit). Typed in full: the engine showed nothing usable. Every simulated sentence ends exact; the columns say how it got there.
