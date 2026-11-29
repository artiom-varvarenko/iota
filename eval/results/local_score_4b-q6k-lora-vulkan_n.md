# Exact sentence in the suggestions

- Model: `initials-expand`
- Test set: `test_v1.jsonl`, 198 rows
- Settings: base_url http://127.0.0.1:8083/v1, samples 6, temperature 0.8, timeout 20.0, concurrency 1, sampling n, fill False, phrase_store empty
- Run at: 2026-11-29 01:18 CET

| Group | Rows | Exact@1 | Exact@3 | No suggestion | Median s per row | Median s to first list | Rows filled later | Shown 1 / 2 / 3 |
|---|---|---|---|---|---|---|---|---|
| **overall** | 198 | 50.0% | 61.6% | 0 | 0.55 | 0.55 | 0 | 108 / 41 / 49 |
| other spoke first | 137 | 59.1% | 67.9% | 0 | 0.55 | 0.55 | 0 | 83 / 26 / 28 |
| user starts | 61 | 29.5% | 47.5% | 0 | 0.55 | 0.55 | 0 | 25 / 15 / 21 |
| letters only | 149 | 46.3% | 60.4% | 0 | 0.55 | 0.55 | 0 | 70 / 35 / 44 |
| with whole words | 49 | 61.2% | 65.3% | 0 | 0.54 | 0.54 | 0 | 38 / 6 / 5 |
| 2-4 words | 45 | 53.3% | 68.9% | 0 | 0.42 | 0.42 | 0 | 21 / 11 / 13 |
| 5-6 words | 85 | 55.3% | 64.7% | 0 | 0.52 | 0.52 | 0 | 51 / 14 / 20 |
| 7-9 words | 68 | 41.2% | 52.9% | 0 | 0.67 | 0.67 | 0 | 36 / 16 / 16 |

Exact@1: the reference sentence is the first suggestion. Exact@3: it is one of the suggestions shown (up to three; "Shown 1 / 2 / 3" counts the rows by how many were shown).
Seconds per row are measured with the concurrency above, so they include waiting for the server.
Against the app's limit of 1.5 s per round: 3 rows took longer (3 of them before the first list), and 0 of the exact@3 hits were in the second or third place of such a row.
