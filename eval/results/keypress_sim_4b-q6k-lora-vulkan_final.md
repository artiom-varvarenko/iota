# Key presses to say the exact sentence

- Model: `initials-expand`
- Test set: `test.jsonl`, 198 rows
- Settings: base_url http://127.0.0.1:8083/v1, samples 6, temperature 0.8, timeout 20.0, concurrency 2, sampling greedy+n, fill True, phrase_store empty
- Run at: 2026-11-29 01:47 CET

| Group | Rows | Presses | Full typing | Saved | Right at first look | Fixed by taps | Typed in full |
|---|---|---|---|---|---|---|---|
| **overall** | 198 | 11.0 | 26.2 | 58.2% | 61.6% | 38.4% | 0.0% |
| other spoke first | 137 | 9.9 | 25.5 | 61.2% | 67.9% | 32.1% | 0.0% |
| user starts | 61 | 13.4 | 28.0 | 52.2% | 47.5% | 52.5% | 0.0% |
| letters only | 149 | 9.5 | 25.3 | 62.4% | 59.7% | 40.3% | 0.0% |
| with whole words | 49 | 15.3 | 29.0 | 47.3% | 67.3% | 32.7% | 0.0% |
| 2-4 words | 45 | 7.1 | 15.2 | 53.2% | 66.7% | 33.3% | 0.0% |
| 5-6 words | 85 | 10.9 | 25.8 | 57.7% | 64.7% | 35.3% | 0.0% |
| 7-9 words | 68 | 13.6 | 34.2 | 60.3% | 54.4% | 45.6% | 0.0% |

Presses and full typing are per sentence. Saved = 1 - presses / characters of the sentences typed in full (spaces included). Right at first look: the exact sentence was among the first three suggestions. Every simulated sentence ends exact; the columns say how it got there.
