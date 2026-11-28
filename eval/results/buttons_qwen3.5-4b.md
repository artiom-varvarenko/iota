| Answer buttons | kind right | kind and options exact | yes_no exact | choice exact | open exact | unusable |
|---|---|---|---|---|---|---|
| built-in rules | 97.1% | 82.9% | 99.3% | 49.1% | 99.0% | 0 |
| qwen3.5:4b (untuned, JSON mode) | 94.5% | 82.1% | 92.8% | 59.8% | 92.7% | 5 |
| qwen3.5:4b, rules where unusable (what the app does) | 96.0% | 83.2% | 93.5% | 60.7% | 94.8% | 0 |

Median seconds per request (qwen3.5:4b): 0.62

Rows: 346 (models/quick-replies/test.jsonl). Command: python eval/buttons_score.py --base-url http://127.0.0.1:11434/v1 --model qwen3.5:4b --ollama
