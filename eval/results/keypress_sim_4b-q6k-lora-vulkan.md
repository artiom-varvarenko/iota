# Key presses to say the exact sentence

- Model: `initials-expand`
- Test set: `test.jsonl`, 198 rows
- Settings: base_url http://127.0.0.1:8083/v1, samples 6, temperature 0.8, timeout 20.0, concurrency 1, phrase_store empty
- Run at: 2026-11-29 00:34 CET

| Group | Rows | Presses | Full typing | Saved | Right at first look | Fixed by taps | Typed in full |
|---|---|---|---|---|---|---|---|
| **overall** | 198 | 10.5 | 26.2 | 60.0% | 61.6% | 37.4% | 1.0% |
| other spoke first | 137 | 9.7 | 25.5 | 61.8% | 67.9% | 30.7% | 1.5% |
| user starts | 61 | 12.3 | 28.0 | 56.2% | 47.5% | 52.5% | 0.0% |
| letters only | 149 | 9.2 | 25.3 | 63.8% | 59.7% | 38.9% | 1.3% |
| with whole words | 49 | 14.6 | 29.0 | 49.8% | 67.3% | 32.7% | 0.0% |
| 2-4 words | 45 | 6.6 | 15.2 | 56.7% | 66.7% | 33.3% | 0.0% |
| 5-6 words | 85 | 10.9 | 25.8 | 57.8% | 64.7% | 32.9% | 2.4% |
| 7-9 words | 68 | 12.7 | 34.2 | 63.0% | 54.4% | 45.6% | 0.0% |

Presses and full typing are per sentence. Saved = 1 - presses / characters of the sentences typed in full (spaces included). Right at first look: the exact sentence was among the first three suggestions. Every simulated sentence ends exact; the columns say how it got there.
