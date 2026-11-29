# Exact sentence in the suggestions

- Model: `initials-expand`
- Test set: `test.jsonl`, 198 rows
- Settings: base_url http://127.0.0.1:8081/v1, samples 6, temperature 0.8, timeout 20.0, concurrency 1, phrase_store empty
- Run at: 2026-11-28 23:50 CET

| Group | Rows | Exact@1 | Exact@3 | No suggestion | Median s per row | Median s to first list | Rows filled later | Shown 1 / 2 / 3 |
|---|---|---|---|---|---|---|---|---|
| **overall** | 198 | 47.0% | 55.1% | 0 | 1.57 | 1.57 | 0 | 106 / 37 / 55 |
| other spoke first | 137 | 51.1% | 58.4% | 0 | 1.60 | 1.60 | 0 | 83 / 23 / 31 |
| user starts | 61 | 37.7% | 47.5% | 0 | 1.49 | 1.49 | 0 | 23 / 14 / 24 |
| letters only | 149 | 39.6% | 50.3% | 0 | 1.56 | 1.56 | 0 | 67 / 32 / 50 |
| with whole words | 49 | 69.4% | 69.4% | 0 | 1.59 | 1.59 | 0 | 39 / 5 / 5 |
| 2-4 words | 45 | 51.1% | 53.3% | 0 | 1.25 | 1.25 | 0 | 25 / 8 / 12 |
| 5-6 words | 85 | 55.3% | 64.7% | 0 | 1.54 | 1.54 | 0 | 49 / 17 / 19 |
| 7-9 words | 68 | 33.8% | 44.1% | 0 | 1.74 | 1.74 | 0 | 32 / 12 / 24 |

Exact@1: the reference sentence is the first suggestion. Exact@3: it is one of the suggestions shown (up to three; "Shown 1 / 2 / 3" counts the rows by how many were shown).
Seconds per row are measured with the concurrency above, so they include waiting for the server.
Against the app's limit of 1.5 s per round: 119 rows took longer (119 of them before the first list), and 12 of the exact@3 hits were in the second or third place of such a row.
