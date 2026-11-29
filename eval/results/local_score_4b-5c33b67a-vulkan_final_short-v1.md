# Exact sentence in the suggestions

- Model: `initials-expand`
- Test set: `test_short_v1.jsonl`, 255 rows
- Settings: base_url http://127.0.0.1:8094/v1, samples 6, temperature 0.8, timeout 20.0, concurrency 1, sampling greedy+n, fill True, phrase_store empty, app_budget False, suggest_budget 20.0, alt_budget 20.0
- Run at: 2026-11-29 11:39 CET

| Group | Rows | Exact@1 | Exact@3 | No suggestion | Median s per row | Median s to first list | Rows filled later | Shown 1 / 2 / 3 |
|---|---|---|---|---|---|---|---|---|
| **overall** | 255 | 65.9% | 82.7% | 1 | 1.29 | 0.86 | 178 | 78 / 76 / 100 |
| other spoke first | 255 | 65.9% | 82.7% | 1 | 1.29 | 0.86 | 178 | 78 / 76 / 100 |
| letters only | 200 | 63.5% | 82.5% | 1 | 1.25 | 0.85 | 134 | 59 / 57 / 83 |
| with whole words | 55 | 74.5% | 83.6% | 0 | 1.63 | 1.03 | 44 | 19 / 19 / 17 |
| 2-4 words | 158 | 71.5% | 85.4% | 1 | 1.24 | 0.82 | 110 | 54 / 49 / 54 |
| 5-6 words | 97 | 56.7% | 78.4% | 0 | 1.37 | 1.19 | 68 | 24 / 27 / 46 |

Exact@1: the reference sentence is the first suggestion. Exact@3: it is one of the suggestions shown (up to three; "Shown 1 / 2 / 3" counts the rows by how many were shown).
Seconds per row are measured with the concurrency above, so they include waiting for the server.
Against the app's limit of 1.5 s per round: 108 rows took longer (59 of them before the first list), and 14 of the exact@3 hits were in the second or third place of such a row.
