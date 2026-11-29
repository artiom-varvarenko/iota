| Answer buttons | kind right | kind and options exact | yes_no exact | choice exact | open exact | unusable |
|---|---|---|---|---|---|---|
| built-in rules | 97.4% | 83.2% | 99.3% | 50.0% | 99.0% | 0 |
| quick-replies (adapter scale 0, JSON mode) | 37.9% | 23.4% | 11.6% | 50.0% | 9.4% | 68 |
| quick-replies, rules where unusable (what the app does) | 57.5% | 41.9% | 39.9% | 51.8% | 33.3% | 0 |

Median seconds per request (quick-replies): 0.31

Rows: 346 (models/quick-replies/test.jsonl). Command: python eval/buttons_score.py --base-url http://127.0.0.1:8082/v1 --model quick-replies --lora-scale 0 --concurrency 1 --label qr-0.8b-untouched-vulkan
