# Exact sentence in the suggestions

- Model: `initials-expand`
- Test set: `test_v1.jsonl`, 198 rows
- Settings: base_url http://127.0.0.1:8083/v1, samples 6, temperature 0.8, timeout 20.0, concurrency 1, sampling separate, fill False, phrase_store empty
- Run at: 2026-11-29 01:16 CET

| Group | Rows | Exact@1 | Exact@3 | No suggestion | Median s per row | Median s to first list | Rows filled later | Shown 1 / 2 / 3 |
|---|---|---|---|---|---|---|---|---|
| **overall** | 198 | 51.0% | 60.6% | 0 | 1.17 | 1.17 | 0 | 109 / 41 / 48 |
| other spoke first | 137 | 61.3% | 67.2% | 0 | 1.17 | 1.17 | 0 | 83 / 27 / 27 |
| user starts | 61 | 27.9% | 45.9% | 0 | 1.19 | 1.19 | 0 | 26 / 14 / 21 |
| letters only | 149 | 47.0% | 59.1% | 0 | 1.17 | 1.17 | 0 | 71 / 35 / 43 |
| with whole words | 49 | 63.3% | 65.3% | 0 | 1.18 | 1.18 | 0 | 38 / 6 / 5 |
| 2-4 words | 45 | 55.6% | 64.4% | 0 | 0.98 | 0.98 | 0 | 22 / 9 / 14 |
| 5-6 words | 85 | 55.3% | 64.7% | 0 | 1.15 | 1.15 | 0 | 51 / 15 / 19 |
| 7-9 words | 68 | 42.6% | 52.9% | 0 | 1.30 | 1.30 | 0 | 36 / 17 / 15 |

Exact@1: the reference sentence is the first suggestion. Exact@3: it is one of the suggestions shown (up to three; "Shown 1 / 2 / 3" counts the rows by how many were shown).
Seconds per row are measured with the concurrency above, so they include waiting for the server.
Against the app's limit of 1.5 s per round: 8 rows took longer (8 of them before the first list), and 0 of the exact@3 hits were in the second or third place of such a row.
