# Key presses to say the exact sentence

- Model: `initials-expand`
- Test set: `test_short_v1.jsonl`, 255 rows
- Settings: base_url http://127.0.0.1:8083/v1, samples 6, temperature 0.8, timeout 20.0, concurrency 2, sampling greedy+n, fill True, phrase_store empty, app_budget False, suggest_budget 20.0, alt_budget 20.0
- Run at: 2026-11-29 12:01 CET

| Group | Rows | Presses | Full typing | Saved | Right at first look | Fixed by taps only | Fixed with a typed word | Typed in full |
|---|---|---|---|---|---|---|---|---|
| **overall** | 255 | 9.3 | 20.4 | 54.4% | 50.6% | 22.7% | 26.7% | 0.0% |
| other spoke first | 255 | 9.3 | 20.4 | 54.4% | 50.6% | 22.7% | 26.7% | 0.0% |
| letters only | 200 | 8.6 | 19.7 | 56.5% | 49.0% | 21.5% | 29.5% | 0.0% |
| with whole words | 55 | 12.0 | 23.0 | 47.8% | 56.4% | 27.3% | 16.4% | 0.0% |
| 2-4 words | 158 | 8.0 | 17.2 | 53.6% | 53.8% | 21.5% | 24.7% | 0.0% |
| 5-6 words | 97 | 11.5 | 25.6 | 55.3% | 45.4% | 24.7% | 29.9% | 0.0% |

Presses and full typing are per sentence. Saved = 1 - presses / characters of the sentences typed in full (spaces included). Right at first look: the exact sentence was among the first three suggestions. Fixed by taps only: reached by tapping wrong words and picking alternatives, with no word typed in full. Fixed with a typed word: at least one word had to be typed in full (its letters, the word key and a submit). Typed in full: the engine showed nothing usable. Every simulated sentence ends exact; the columns say how it got there.
