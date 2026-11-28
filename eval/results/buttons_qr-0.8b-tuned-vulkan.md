| Answer buttons | kind right | kind and options exact | yes_no exact | choice exact | open exact | unusable |
|---|---|---|---|---|---|---|
| built-in rules | 97.1% | 82.9% | 99.3% | 49.1% | 99.0% | 0 |
| tuned Qwen3.5-0.8B, fae7eb3c (llama.cpp Vulkan, JSON mode) | 98.6% | 94.5% | 98.6% | 85.7% | 99.0% | 2 |
| tuned 0.8B, rules where unusable (what the app does) | 99.1% | 94.8% | 98.6% | 86.6% | 99.0% | 0 |

Exact: 327/346; by kind (exact/rows): {'yes_no': '136/138', 'choice': '96/112', 'open': '95/96'}. Median seconds per request, one at a time: 0.144 (mean 0.144).
Rows: 346 (models/quick-replies/test.jsonl). Server: llama-server b12842 Vulkan, base Qwen3.5-0.8B-Q8_0.gguf + --lora quick-replies-0.8b-lora-f16.gguf, temperature 0, response_format json_object, parsed by oneletter.engine.parse_buttons.
