# Exact sentence in the suggestions

- Model: `initials-expand`
- Test set: `test_v1.jsonl`, 198 rows
- Settings: base_url http://127.0.0.1:8083/v1, samples 6, temperature 0.8, timeout 20.0, concurrency 1, sampling greedy+n, fill False, phrase_store empty
- Run at: 2026-11-29 01:12 CET

| Group | Rows | Exact@1 | Exact@3 | No suggestion | Median s per row | Median s to first list | Rows filled later | Shown 1 / 2 / 3 |
|---|---|---|---|---|---|---|---|---|
| **overall** | 198 | 51.0% | 61.6% | 0 | 0.91 | 0.91 | 0 | 108 / 42 / 48 |
| other spoke first | 137 | 61.3% | 67.9% | 0 | 0.93 | 0.93 | 0 | 83 / 27 / 27 |
| user starts | 61 | 27.9% | 47.5% | 0 | 0.88 | 0.88 | 0 | 25 / 15 / 21 |
| letters only | 149 | 47.0% | 59.7% | 0 | 0.90 | 0.90 | 0 | 70 / 36 / 43 |
| with whole words | 49 | 63.3% | 67.3% | 0 | 0.94 | 0.94 | 0 | 38 / 6 / 5 |
| 2-4 words | 45 | 55.6% | 66.7% | 0 | 0.77 | 0.77 | 0 | 21 / 11 / 13 |
| 5-6 words | 85 | 55.3% | 64.7% | 0 | 0.87 | 0.87 | 0 | 51 / 14 / 20 |
| 7-9 words | 68 | 42.6% | 54.4% | 0 | 1.06 | 1.06 | 0 | 36 / 17 / 15 |

Exact@1: the reference sentence is the first suggestion. Exact@3: it is one of the suggestions shown (up to three; "Shown 1 / 2 / 3" counts the rows by how many were shown).
Seconds per row are measured with the concurrency above, so they include waiting for the server.
Against the app's limit of 1.5 s per round: 33 rows took longer (33 of them before the first list), and 1 of the exact@3 hits were in the second or third place of such a row.
