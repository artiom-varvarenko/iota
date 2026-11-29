# Key presses to say the exact sentence

- Model: `initials-expand`
- Test set: `test_short_v1.jsonl`, 255 rows
- Settings: base_url http://127.0.0.1:8094/v1, samples 6, temperature 0.8, timeout 20.0, concurrency 2, sampling greedy+n, fill True, phrase_store empty, app_budget False, suggest_budget 20.0, alt_budget 20.0
- Run at: 2026-11-29 11:54 CET

| Group | Rows | Presses | Full typing | Saved | Right at first look | Fixed by taps only | Fixed with a typed word | Typed in full |
|---|---|---|---|---|---|---|---|---|
| **overall** | 255 | 7.0 | 20.4 | 65.4% | 81.6% | 9.8% | 8.6% | 0.0% |
| other spoke first | 255 | 7.0 | 20.4 | 65.4% | 81.6% | 9.8% | 8.6% | 0.0% |
| letters only | 200 | 6.0 | 19.7 | 69.5% | 82.0% | 8.0% | 10.0% | 0.0% |
| with whole words | 55 | 10.9 | 23.0 | 52.7% | 80.0% | 16.4% | 3.6% | 0.0% |
| 2-4 words | 158 | 5.8 | 17.2 | 66.4% | 84.8% | 7.6% | 7.6% | 0.0% |
| 5-6 words | 97 | 9.1 | 25.6 | 64.4% | 76.3% | 13.4% | 10.3% | 0.0% |

Presses and full typing are per sentence. Saved = 1 - presses / characters of the sentences typed in full (spaces included). Right at first look: the exact sentence was among the first three suggestions. Fixed by taps only: reached by tapping wrong words and picking alternatives, with no word typed in full. Fixed with a typed word: at least one word had to be typed in full (its letters, the word key and a submit). Typed in full: the engine showed nothing usable. Every simulated sentence ends exact; the columns say how it got there.
