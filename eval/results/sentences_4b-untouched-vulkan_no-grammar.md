# Sentences, 4b-untouched-vulkan_no-grammar

| rows | exact | exact % | rows with a heard line | exact there | exact % there | median s |
|---|---|---|---|---|---|---|
| 198 | 13 | 6.6 | 137 | 10 | 7.3 | 0.248 |

Setup: server: llama.cpp llama-server (Vulkan), Qwen3.5-4B Q6_K with the tuned adapter loaded; lora_scale: 0.0; adapter: off for every request; grammar: none; system_prompt: models/initials-expand/job_description.json task_description; decoding: temperature 0, thinking off, max_tokens 40, one request at a time; few_shot: None; few_shot_examples: 0; heard: as in the test row; test: models/initials-expand/test.jsonl

Command: python eval/sentence_baselines.py --lora-scale 0 --no-grammar --label 4b-untouched-vulkan_no-grammar
