# Key presses to say the exact sentence

- Model: `initials-expand`
- Test set: `test.jsonl`, 198 rows
- Settings: base_url http://127.0.0.1:8094/v1, samples 6, temperature 0.8, timeout 20.0, concurrency 2, sampling greedy+n, fill True, phrase_store empty, app_budget False, suggest_budget 20.0, alt_budget 20.0
- Run at: 2026-11-29 11:50 CET

| Group | Rows | Presses | Full typing | Saved | Right at first look | Fixed by taps only | Fixed with a typed word | Typed in full |
|---|---|---|---|---|---|---|---|---|
| **overall** | 198 | 10.4 | 26.2 | 60.5% | 66.7% | 17.2% | 16.2% | 0.0% |
| other spoke first | 137 | 9.3 | 25.5 | 63.3% | 73.7% | 16.8% | 9.5% | 0.0% |
| user starts | 61 | 12.7 | 28.0 | 54.6% | 50.8% | 18.0% | 31.1% | 0.0% |
| letters only | 149 | 9.2 | 25.3 | 63.6% | 62.4% | 18.8% | 18.8% | 0.0% |
| with whole words | 49 | 13.9 | 29.0 | 52.1% | 79.6% | 12.2% | 8.2% | 0.0% |
| 2-4 words | 45 | 6.8 | 15.2 | 55.3% | 71.1% | 13.3% | 15.6% | 0.0% |
| 5-6 words | 85 | 10.1 | 25.8 | 60.9% | 72.9% | 14.1% | 12.9% | 0.0% |
| 7-9 words | 68 | 13.1 | 34.2 | 61.6% | 55.9% | 23.5% | 20.6% | 0.0% |

Presses and full typing are per sentence. Saved = 1 - presses / characters of the sentences typed in full (spaces included). Right at first look: the exact sentence was among the first three suggestions. Fixed by taps only: reached by tapping wrong words and picking alternatives, with no word typed in full. Fixed with a typed word: at least one word had to be typed in full (its letters, the word key and a submit). Typed in full: the engine showed nothing usable. Every simulated sentence ends exact; the columns say how it got there.
