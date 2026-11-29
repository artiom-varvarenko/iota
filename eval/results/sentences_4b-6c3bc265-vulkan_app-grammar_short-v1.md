# Sentences, 4b-6c3bc265-vulkan_app-grammar_short-v1

| rows | exact | exact % | rows with a heard line | exact there | exact % there | median s |
|---|---|---|---|---|---|---|
| 255 | 106 | 41.6 | 255 | 106 | 41.6 | 0.268 |

Setup: server: llama.cpp llama-server (Vulkan), Qwen3.5-4B Q6_K with the tuned adapter loaded; lora_scale: None; adapter: on (server default); grammar: oneletter.llm.build_grammar (the app's); system_prompt: models/initials-expand/job_description.json task_description; decoding: temperature 0, thinking off, max_tokens 40, one request at a time; few_shot: None; few_shot_examples: 0; heard: as in the test row; test: models/initials-expand/test_short_v1.jsonl

Command: python eval/sentence_baselines.py --url http://127.0.0.1:8093/v1 --test models/initials-expand/test_short_v1.jsonl --label 4b-6c3bc265-vulkan_app-grammar_short-v1
