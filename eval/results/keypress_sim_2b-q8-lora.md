# Key presses to say the exact sentence

- Model: `initials-expand`
- Test set: `test.jsonl`, 198 rows
- Settings: base_url http://127.0.0.1:8081/v1, samples 6, temperature 0.8, timeout 20.0, concurrency 1, phrase_store empty
- Run at: 2026-11-29 00:03 CET

| Group | Rows | Presses | Full typing | Saved | Right at first look | Fixed by taps | Typed in full |
|---|---|---|---|---|---|---|---|
| **overall** | 198 | 10.9 | 26.2 | 58.5% | 55.1% | 43.9% | 1.0% |
| other spoke first | 137 | 10.1 | 25.5 | 60.3% | 58.4% | 40.1% | 1.5% |
| user starts | 61 | 12.7 | 28.0 | 54.7% | 47.5% | 52.5% | 0.0% |
| letters only | 149 | 9.7 | 25.3 | 61.7% | 50.3% | 48.3% | 1.3% |
| with whole words | 49 | 14.5 | 29.0 | 50.0% | 69.4% | 30.6% | 0.0% |
| 2-4 words | 45 | 7.5 | 15.2 | 50.9% | 53.3% | 46.7% | 0.0% |
| 5-6 words | 85 | 10.8 | 25.8 | 58.0% | 64.7% | 32.9% | 2.4% |
| 7-9 words | 68 | 13.3 | 34.2 | 61.1% | 44.1% | 55.9% | 0.0% |

Presses and full typing are per sentence. Saved = 1 - presses / characters of the sentences typed in full (spaces included). Right at first look: the exact sentence was among the first three suggestions. Every simulated sentence ends exact; the columns say how it got there.
