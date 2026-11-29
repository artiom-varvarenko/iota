# Key presses to say the exact sentence

- Model: `initials-expand`
- Test set: `test_v1.jsonl`, 50 rows
- Settings: base_url http://127.0.0.1:8083/v1, samples 6, temperature 0.8, timeout 20.0, concurrency 1, sampling greedy+n, fill False, phrase_store empty
- Run at: 2026-11-29 01:28 CET

| Group | Rows | Presses | Full typing | Saved | Right at first look | Fixed by taps | Typed in full |
|---|---|---|---|---|---|---|---|
| **overall** | 50 | 11.2 | 26.2 | 57.2% | 56.0% | 44.0% | 0.0% |
| other spoke first | 30 | 10.3 | 26.0 | 60.3% | 60.0% | 40.0% | 0.0% |
| user starts | 20 | 12.5 | 26.4 | 52.7% | 50.0% | 50.0% | 0.0% |
| letters only | 38 | 10.3 | 25.1 | 59.0% | 52.6% | 47.4% | 0.0% |
| with whole words | 12 | 14.1 | 29.6 | 52.4% | 66.7% | 33.3% | 0.0% |
| 2-4 words | 13 | 7.8 | 16.3 | 52.4% | 61.5% | 38.5% | 0.0% |
| 5-6 words | 19 | 11.1 | 25.3 | 56.1% | 52.6% | 47.4% | 0.0% |
| 7-9 words | 18 | 13.8 | 34.2 | 59.7% | 55.6% | 44.4% | 0.0% |

Presses and full typing are per sentence. Saved = 1 - presses / characters of the sentences typed in full (spaces included). Right at first look: the exact sentence was among the first three suggestions. Every simulated sentence ends exact; the columns say how it got there.
