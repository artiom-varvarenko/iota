# Type blind, look once: looks at the suggestions per sentence (simulation)

| Group | Rows | One Letter looks | strict (2 per correction) | one look only | Word completion looks (at least) | One Letter presses | Word completion presses |
|---|---|---|---|---|---|---|---|
| overall | 198 | 1.59 | 2.18 | 61.6% | 5.65 | 10.96 | 11.13 |
| other spoke first | 137 | 1.45 | 1.91 | 67.9% | 5.53 | 9.87 | 10.81 |
| user starts | 61 | 1.90 | 2.80 | 47.5% | 5.90 | 13.41 | 11.85 |

Rows where One Letter needs fewer looks: 189 of 198; more looks: 2.

One Letter: one look after typing the letters blind, plus one per correction. Word completion: at least one look per word (a lower bound). Sources: eval/results/keypress_sim_4b-q6k-lora-vulkan_final.json, eval/results/wordcomplete_baseline.json. Command: python eval/looks_count.py
