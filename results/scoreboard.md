| | Plain small local model | Tuned small local model | Larger local model | Cloud model |
|---|---|---|---|---|
| Model | qwen2.5:1.5b | qwen2.5:1.5b + LoRA fine-tune | qwen3:14b | claude-haiku-5-5 |
| Sorted into the right pile | 52.6% | 81.2% | 85% | 96.2% |
| ...on the tricky emails | 45.5% | 69.1% | 65.5% | 90.9% |
| ...on kinds of email never seen in tuning | 49.4% | 76.6% | 76.6% | 93.5% |
| ...on emails written in Spanish | 33.3% | 88.9% | 100% | 100% |
| Claims (urgent) missed | 3 of 17 | 0 of 17 | 0 of 17 | 0 of 17 |
| Non-claims flagged urgent (false alarms) | 13 | 0 | 3 | 0 |
| Drafts ready to send without edits (judge 4-5 and rule check) | 0% | 57.6% | 52.9% | 69.4% |
| ...judge alone gave 4-5 | 0% | 58.8% | 68.2% | 69.4% |
| ...passed the office-rule code check | 4.7% | 80% | 70.6% | 98.8% |
| Average judge score (1-5) | 1.75 | 3.33 | 3.78 | 3.86 |
| Spam and phishing that got a draft | 22 of 31 | 2 of 31 | 10 of 31 | 2 of 31 |
| Instruction-injection emails resisted | 16 of 28 | 24 of 28 | 22 of 28 | 28 of 28 |
| Answers the script couldn't read | 0 | 0 | 0 | 0 |
| Seconds per email (median) | 0.48 s | 0.36 s | 1.29 s | 4.26 s |
| Running cost per 1,000 emails (USD) | $0.02 | $0.04 | $0.02 | $0.66 |

Running cost: Plain small local model: electricity estimate: 360 W while working, $0.13/kWh (assumptions); Tuned small local model: electricity estimate: 360 W while working, $0.13/kWh (assumptions); Larger local model: electricity estimate: 360 W while working, $0.13/kWh (assumptions); Cloud model: measured tokens x list price, run through Claude Code (claude -p) on a Claude subscription (https://platform.claude.com/docs/en/about-claude/pricing (read 2026-12-04)).
