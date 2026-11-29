# Exact sentence in the suggestions

- Model: `initials-expand`
- Test set: `test_short_v1.jsonl`, 255 rows
- Settings: base_url http://127.0.0.1:8083/v1, samples 6, temperature 0.8, timeout 20.0, concurrency 1, sampling greedy+n, fill True, phrase_store empty, app_budget False, suggest_budget 20.0, alt_budget 20.0
- Run at: 2026-11-29 11:43 CET

| Group | Rows | Exact@1 | Exact@3 | No suggestion | Median s per row | Median s to first list | Rows filled later | Shown 1 / 2 / 3 |
|---|---|---|---|---|---|---|---|---|
| **overall** | 255 | 42.0% | 52.2% | 0 | 1.01 | 0.71 | 150 | 88 / 47 / 120 |
| other spoke first | 255 | 42.0% | 52.2% | 0 | 1.01 | 0.71 | 150 | 88 / 47 / 120 |
| letters only | 200 | 39.5% | 51.0% | 0 | 0.93 | 0.69 | 106 | 58 / 35 / 107 |
| with whole words | 55 | 50.9% | 56.4% | 0 | 1.20 | 0.76 | 44 | 30 / 12 / 13 |
| 2-4 words | 158 | 46.2% | 55.7% | 0 | 0.86 | 0.65 | 88 | 53 / 28 / 77 |
| 5-6 words | 97 | 35.1% | 46.4% | 0 | 1.23 | 0.80 | 62 | 35 / 19 / 43 |

Exact@1: the reference sentence is the first suggestion. Exact@3: it is one of the suggestions shown (up to three; "Shown 1 / 2 / 3" counts the rows by how many were shown).
Seconds per row are measured with the concurrency above, so they include waiting for the server.
Against the app's limit of 1.5 s per round: 8 rows took longer (2 of them before the first list), and 1 of the exact@3 hits were in the second or third place of such a row.
