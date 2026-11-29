# Sentences, 4b-untouched-vulkan_app-grammar_fewshot4-set2

| rows | exact | exact % | rows with a heard line | exact there | exact % there | median s |
|---|---|---|---|---|---|---|
| 198 | 27 | 13.6 | 137 | 23 | 16.8 | 0.367 |

Setup: server: llama.cpp llama-server (Vulkan), Qwen3.5-4B Q6_K with the tuned adapter loaded; lora_scale: 0.0; adapter: off for every request; grammar: oneletter.llm.build_grammar (the app's); system_prompt: models/initials-expand/job_description.json task_description; decoding: temperature 0, thinking off, max_tokens 40, one request at a time; few_shot: eval/fewshot_initials-expand_set2.json; few_shot_examples: 4; heard: as in the test row; test: models/initials-expand/test.jsonl

Command: python eval/sentence_baselines.py --lora-scale 0 --few-shot eval/fewshot_initials-expand_set2.json --label 4b-untouched-vulkan_app-grammar_fewshot4-set2
