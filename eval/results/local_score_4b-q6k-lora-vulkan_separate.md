# Exact sentence in the suggestions

- Model: `initials-expand`
- Test set: `test_v1.jsonl`, 198 rows
- Settings: base_url http://127.0.0.1:8083/v1, samples 6, temperature 0.8, timeout 20.0, concurrency 1, sampling separate, fill False, phrase_store empty
- Run at: 2026-11-29 01:16 CET

| Group | Rows | Exact@1 | Exact@3 | No suggestion | Median s per row | Median s to first list | Rows filled later |
|---|---|---|---|---|---|---|---|
| **overall** | 198 | 51.0% | 60.6% | 0 | 1.17 | 1.17 | 0 |
| other spoke first | 137 | 61.3% | 67.2% | 0 | 1.17 | 1.17 | 0 |
| user starts | 61 | 27.9% | 45.9% | 0 | 1.19 | 1.19 | 0 |
| letters only | 149 | 47.0% | 59.1% | 0 | 1.17 | 1.17 | 0 |
| with whole words | 49 | 63.3% | 65.3% | 0 | 1.18 | 1.18 | 0 |
| 2-4 words | 45 | 55.6% | 64.4% | 0 | 0.98 | 0.98 | 0 |
| 5-6 words | 85 | 55.3% | 64.7% | 0 | 1.15 | 1.15 | 0 |
| 7-9 words | 68 | 42.6% | 52.9% | 0 | 1.30 | 1.30 | 0 |

Exact@1: the reference sentence is the first suggestion. Exact@3: it is one of the three shown.
Seconds per row are measured with the concurrency above, so they include waiting for the server.
