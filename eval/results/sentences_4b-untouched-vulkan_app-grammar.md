# Sentences, 4b-untouched-vulkan_app-grammar

| rows | exact | exact % | rows with a heard line | exact there | exact % there | median s |
|---|---|---|---|---|---|---|
| 198 | 24 | 12.1 | 137 | 20 | 14.6 | 0.646 |

Setup: server: llama.cpp llama-server (Vulkan), Qwen3.5-4B Q6_K with the tuned adapter loaded; lora_scale: 0.0; adapter: off for every request; grammar: oneletter.llm.build_grammar (the app's); system_prompt: models/initials-expand/job_description.json task_description; decoding: temperature 0, thinking off, max_tokens 40, one request at a time; few_shot: None; few_shot_examples: 0; heard: as in the test row; test: models/initials-expand/test.jsonl

Command: python eval/sentence_baselines.py --lora-scale 0 --label 4b-untouched-vulkan_app-grammar
