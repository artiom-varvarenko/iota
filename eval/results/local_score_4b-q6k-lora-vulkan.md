# Exact sentence in the suggestions

- Model: `initials-expand`
- Test set: `test.jsonl`, 198 rows
- Settings: base_url http://127.0.0.1:8083/v1, samples 6, temperature 0.8, timeout 20.0, concurrency 1, phrase_store empty
- Run at: 2026-11-29 00:26 CET

| Group | Rows | Exact@1 | Exact@3 | No suggestion | Median s per row | Median s to first list | Rows filled later | Shown 1 / 2 / 3 |
|---|---|---|---|---|---|---|---|---|
| **overall** | 198 | 50.5% | 61.6% | 0 | 0.89 | 0.89 | 0 | 108 / 42 / 48 |
| other spoke first | 137 | 60.6% | 67.9% | 0 | 0.88 | 0.88 | 0 | 83 / 27 / 27 |
| user starts | 61 | 27.9% | 47.5% | 0 | 0.91 | 0.91 | 0 | 25 / 15 / 21 |
| letters only | 149 | 46.3% | 59.7% | 0 | 0.89 | 0.89 | 0 | 70 / 36 / 43 |
| with whole words | 49 | 63.3% | 67.3% | 0 | 0.89 | 0.89 | 0 | 38 / 6 / 5 |
| 2-4 words | 45 | 55.6% | 66.7% | 0 | 0.74 | 0.74 | 0 | 21 / 11 / 13 |
| 5-6 words | 85 | 55.3% | 64.7% | 0 | 0.86 | 0.86 | 0 | 51 / 15 / 19 |
| 7-9 words | 68 | 41.2% | 54.4% | 0 | 0.98 | 0.98 | 0 | 36 / 16 / 16 |

Exact@1: the reference sentence is the first suggestion. Exact@3: it is one of the suggestions shown (up to three; "Shown 1 / 2 / 3" counts the rows by how many were shown).
Seconds per row are measured with the concurrency above, so they include waiting for the server.
Against the app's limit of 1.5 s per round: 0 rows took longer (0 of them before the first list), and 0 of the exact@3 hits were in the second or third place of such a row.
