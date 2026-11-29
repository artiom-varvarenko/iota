# Exact sentence in the suggestions

- Model: `initials-expand`
- Test set: `test.jsonl`, 198 rows
- Settings: base_url http://127.0.0.1:8094/v1, samples 6, temperature 0.8, timeout 20.0, concurrency 1, sampling greedy+n, fill True, phrase_store empty, app_budget False, suggest_budget 20.0, alt_budget 20.0
- Run at: 2026-11-29 11:31 CET

| Group | Rows | Exact@1 | Exact@3 | No suggestion | Median s per row | Median s to first list | Rows filled later | Shown 1 / 2 / 3 |
|---|---|---|---|---|---|---|---|---|
| **overall** | 198 | 57.1% | 68.7% | 0 | 0.97 | 0.73 | 111 | 66 / 30 / 102 |
| other spoke first | 137 | 65.7% | 75.9% | 0 | 1.00 | 0.74 | 88 | 56 / 22 / 59 |
| user starts | 61 | 37.7% | 52.5% | 0 | 0.87 | 0.71 | 23 | 10 / 8 / 43 |
| letters only | 149 | 49.7% | 64.4% | 0 | 0.89 | 0.73 | 72 | 41 / 17 / 91 |
| with whole words | 49 | 79.6% | 81.6% | 0 | 1.10 | 0.74 | 39 | 25 / 13 / 11 |
| 2-4 words | 45 | 62.2% | 73.3% | 0 | 0.74 | 0.60 | 24 | 19 / 5 / 21 |
| 5-6 words | 85 | 65.9% | 75.3% | 0 | 1.06 | 0.70 | 56 | 33 / 16 / 36 |
| 7-9 words | 68 | 42.6% | 57.4% | 0 | 1.03 | 0.85 | 31 | 14 / 9 / 45 |

Exact@1: the reference sentence is the first suggestion. Exact@3: it is one of the suggestions shown (up to three; "Shown 1 / 2 / 3" counts the rows by how many were shown).
Seconds per row are measured with the concurrency above, so they include waiting for the server.
Against the app's limit of 1.5 s per round: 23 rows took longer (13 of them before the first list), and 1 of the exact@3 hits were in the second or third place of such a row.
