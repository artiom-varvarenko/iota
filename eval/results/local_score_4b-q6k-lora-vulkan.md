# Exact sentence in the suggestions

- Model: `initials-expand`
- Test set: `test.jsonl`, 198 rows
- Settings: base_url http://127.0.0.1:8083/v1, samples 6, temperature 0.8, timeout 20.0, concurrency 1, phrase_store empty
- Run at: 2026-11-29 00:26 CET

| Group | Rows | Exact@1 | Exact@3 | No suggestion | Median s per row |
|---|---|---|---|---|---|
| **overall** | 198 | 50.5% | 61.6% | 0 | 0.89 |
| other spoke first | 137 | 60.6% | 67.9% | 0 | 0.88 |
| user starts | 61 | 27.9% | 47.5% | 0 | 0.91 |
| letters only | 149 | 46.3% | 59.7% | 0 | 0.89 |
| with whole words | 49 | 63.3% | 67.3% | 0 | 0.89 |
| 2-4 words | 45 | 55.6% | 66.7% | 0 | 0.74 |
| 5-6 words | 85 | 55.3% | 64.7% | 0 | 0.86 |
| 7-9 words | 68 | 41.2% | 54.4% | 0 | 0.98 |

Exact@1: the reference sentence is the first suggestion. Exact@3: it is one of the three shown.
Seconds per row are measured with the concurrency above, so they include waiting for the server.
