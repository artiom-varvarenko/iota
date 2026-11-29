# Exact sentence in the suggestions

- Model: `initials-expand`
- Test set: `test.jsonl`, 198 rows
- Settings: base_url http://127.0.0.1:8083/v1, samples 6, temperature 0.8, timeout 20.0, concurrency 1, sampling greedy+n, fill True, phrase_store empty
- Run at: 2026-11-29 01:59 CET

| Group | Rows | Exact@1 | Exact@3 | No suggestion | Median s per row | Median s to first list | Rows filled later | Shown 1 / 2 / 3 |
|---|---|---|---|---|---|---|---|---|
| **overall** | 198 | 51.0% | 62.1% | 0 | 1.33 | 0.95 | 150 | 96 / 39 / 63 |
| other spoke first | 137 | 61.3% | 68.6% | 0 | 1.33 | 0.91 | 110 | 74 / 25 / 38 |
| user starts | 61 | 27.9% | 47.5% | 0 | 1.34 | 1.01 | 40 | 22 / 14 / 25 |
| letters only | 149 | 47.0% | 59.7% | 0 | 1.30 | 0.94 | 106 | 63 / 31 / 55 |
| with whole words | 49 | 63.3% | 69.4% | 0 | 1.38 | 0.95 | 44 | 33 / 8 / 8 |
| 2-4 words | 45 | 55.6% | 66.7% | 0 | 0.89 | 0.69 | 32 | 21 / 9 / 15 |
| 5-6 words | 85 | 55.3% | 64.7% | 0 | 1.32 | 0.90 | 65 | 47 / 16 / 22 |
| 7-9 words | 68 | 42.6% | 55.9% | 0 | 1.65 | 1.13 | 53 | 28 / 14 / 26 |

Exact@1: the reference sentence is the first suggestion. Exact@3: it is one of the suggestions shown (up to three; "Shown 1 / 2 / 3" counts the rows by how many were shown).
Seconds per row are measured with the concurrency above, so they include waiting for the server.
Against the app's limit of 1.5 s per round: 66 rows took longer (8 of them before the first list), and 8 of the exact@3 hits were in the second or third place of such a row.
