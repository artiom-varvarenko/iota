# Own sentences first: a day of turns with the phrase store filling up

- Candidates: saved runs: eval/results/local_score_4b-q6k-lora-vulkan_final.json (suggestions shown, up to three) and eval/results/context_pairs_4b-tuned-vulkan.json (one greedy answer per side)
- Every ranked model sentence kept: no, see below
- Key presses without the store: `eval/results/keypress_sim_4b-q6k-lora-vulkan_final.json`
- Command: `python eval/phrase_day.py`

| | one day (198 turns) | the next day (198 turns) | same letters, another question (60 turns) |
|---|---|---|---|
| Turns where the store holds a sentence that fits the letters | 1 | 198 | 60 |
| ... of them after a heard line | 0 | 137 | 60 |
| A said-before sentence takes first place (the app, with the rule) | 1 | 155 | 3 |
| ... and it is the sentence the user wants | 0 | 153 | 0 |
| ... and it is not | 1 | 2 | 3 |
| Without the heard-line rule: a said-before sentence first and wrong | 1 | 2 | 60 |
| ... of them the rule puts the model's guess first | 0 | 0 | 57 |
| ... and that guess is right | 0 | 0 | 26 |
| The rule moves a right said-before sentence to second | 0 | 43 | 0 |
| First suggestion right, with the rule | 0 | 153 | 26 |
| First suggestion right, without the rule | 0 | 196 | 0 |
| The wanted sentence among the three, store empty | 1 | 123 | 26 |
| The wanted sentence among the three, with the store | 1 | 198 | 26 |
| The store brings it into the three | 0 | 75 | 0 |
| The store pushes it out of the three | 0 | 0 | 0 |
| Key presses saved on those turns (all turns of the replay) | 0 | 570 | - |
| ... per turn the store helps | - | 7.6 | - |
| Key presses per sentence, store empty (saved simulation) | 10.96 | 10.96 | - |
| Key presses per sentence, with the store | 10.96 | 8.08 | - |

The saved runs kept only the sentences shown (up to three per row, one greedy answer per pair side), not every sentence the model ranked. The engine lets a said-before sentence lead when the model also wrote it anywhere in its ranked list (up to seven), so with these candidates the rule sees fewer of the model's sentences than in the app, and the count of said-before sentences in first place is a lower bound. `--ask` makes the full lists.

Every turn with a said-before sentence is in the JSON file, with what was shown.
