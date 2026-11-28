# Exact sentence in the suggestions

- Model: `initials-expand`
- Test set: `test.jsonl`, 198 rows
- Settings: base_url http://127.0.0.1:8081/v1, samples 6, temperature 0.8, timeout 20.0, concurrency 1, phrase_store empty
- Run at: 2026-11-28 23:50 CET

| Group | Rows | Exact@1 | Exact@3 | No suggestion | Median s per row |
|---|---|---|---|---|---|
| **overall** | 198 | 47.0% | 55.1% | 0 | 1.57 |
| other spoke first | 137 | 51.1% | 58.4% | 0 | 1.60 |
| user starts | 61 | 37.7% | 47.5% | 0 | 1.49 |
| letters only | 149 | 39.6% | 50.3% | 0 | 1.56 |
| with whole words | 49 | 69.4% | 69.4% | 0 | 1.59 |
| 2-4 words | 45 | 51.1% | 53.3% | 0 | 1.25 |
| 5-6 words | 85 | 55.3% | 64.7% | 0 | 1.54 |
| 7-9 words | 68 | 33.8% | 44.1% | 0 | 1.74 |

Exact@1: the reference sentence is the first suggestion. Exact@3: it is one of the three shown.
Seconds per row are measured with the concurrency above, so they include waiting for the server.
