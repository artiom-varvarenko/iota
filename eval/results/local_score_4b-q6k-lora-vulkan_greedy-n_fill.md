# Exact sentence in the suggestions

- Model: `initials-expand`
- Test set: `test_v1.jsonl`, 198 rows
- Settings: base_url http://127.0.0.1:8083/v1, samples 6, temperature 0.8, timeout 20.0, concurrency 1, sampling greedy+n, fill True, phrase_store empty
- Run at: 2026-11-29 01:22 CET

| Group | Rows | Exact@1 | Exact@3 | No suggestion | Median s per row | Median s to first list | Rows filled later | Shown 1 / 2 / 3 |
|---|---|---|---|---|---|---|---|---|
| **overall** | 198 | 51.0% | 62.6% | 0 | 1.27 | 0.92 | 150 | 96 / 39 / 63 |
| other spoke first | 137 | 61.3% | 69.3% | 0 | 1.28 | 0.91 | 110 | 74 / 25 / 38 |
| user starts | 61 | 27.9% | 47.5% | 0 | 1.26 | 0.95 | 40 | 22 / 14 / 25 |
| letters only | 149 | 47.0% | 59.7% | 0 | 1.25 | 0.91 | 106 | 63 / 31 / 55 |
| with whole words | 49 | 63.3% | 71.4% | 0 | 1.36 | 0.94 | 44 | 33 / 8 / 8 |
| 2-4 words | 45 | 55.6% | 66.7% | 0 | 0.91 | 0.66 | 32 | 21 / 9 / 15 |
| 5-6 words | 85 | 55.3% | 64.7% | 0 | 1.25 | 0.89 | 65 | 47 / 16 / 22 |
| 7-9 words | 68 | 42.6% | 57.4% | 0 | 1.51 | 1.07 | 53 | 28 / 14 / 26 |

Exact@1: the reference sentence is the first suggestion. Exact@3: it is one of the suggestions shown (up to three; "Shown 1 / 2 / 3" counts the rows by how many were shown).
Seconds per row are measured with the concurrency above, so they include waiting for the server.
Against the app's limit of 1.5 s per round: 54 rows took longer (13 of them before the first list), and 7 of the exact@3 hits were in the second or third place of such a row.
