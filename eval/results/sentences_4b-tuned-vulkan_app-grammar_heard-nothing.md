# Sentences, 4b-tuned-vulkan_app-grammar_heard-nothing

| rows | exact | exact % | rows with a heard line | exact there | exact % there | median s |
|---|---|---|---|---|---|---|
| 198 | 43 | 21.7 | 137 | 25 | 18.2 | 0.343 |

Setup: server: llama.cpp llama-server (Vulkan), Qwen3.5-4B Q6_K with the tuned adapter loaded; lora_scale: None; adapter: on (server default); grammar: oneletter.llm.build_grammar (the app's); system_prompt: models/initials-expand/job_description.json task_description; decoding: temperature 0, thinking off, max_tokens 40, one request at a time; few_shot: None; few_shot_examples: 0; heard: replaced by (nothing); test: models/initials-expand/test.jsonl

Command: python eval/sentence_baselines.py --heard-nothing --label 4b-tuned-vulkan_app-grammar_heard-nothing
