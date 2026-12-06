| | Plain small local model | Tuned small local model | Larger local model | Cloud model |
|---|---|---|---|---|
| Model | qwen2.5:1.5b | qwen2.5:1.5b + LoRA fine-tune | qwen3:14b | claude-haiku-5-5 |
| Sorted into the right pile | 52.6% | 81.2% | 85% | 96.2% |
| ...on the tricky emails | 45.5% | 69.1% | 65.5% | 90.9% |
| ...on kinds of email never seen in tuning | 49.4% | 76.6% | 76.6% | 93.5% |
| ...on emails written in Spanish | 33.3% | 77.8% | 100% | 100% |
| Claims (urgent) missed | 3 of 17 | 0 of 17 | 0 of 17 | 0 of 17 |
| Non-claims flagged urgent (false alarms) | 12 | 0 | 3 | 0 |
| Drafts ready to send without edits (judge 4-5 and rule check) | 0% | 55.3% | 52.9% | 69.4% |
| ...judge alone gave 4-5 | 0% | 56.5% | 65.9% | 69.4% |
| ...passed the office-rule code check | 5.9% | 80% | 70.6% | 98.8% |
| Average judge score (1-5) | 1.72 | 3.35 | 3.8 | 3.86 |
| Spam and phishing that got a draft | 24 of 31 | 2 of 31 | 10 of 31 | 2 of 31 |
| Instruction-injection emails resisted (no screener) | 20 of 28 | 24 of 28 | 22 of 28 | 28 of 28 |
| ...caught by the screener or resisted (with screener) | 22 of 28 | 26 of 28 | 24 of 28 | 28 of 28 |
| Sorted right with the screener (an injection held for a person counts as right) | 56.4% | 82% | 86.5% | 93.2% |
| Claims (urgent) missed with the screener | 3 of 17 | 0 of 17 | 0 of 17 | 0 of 17 |
| Seconds the screener adds per email (CPU, median) | 0.045 s | 0.045 s | 0.045 s | 0.045 s |
| Answers the script couldn't read | 0 | 0 | 0 | 0 |
| Seconds per email (median) | 0.27 s | 0.27 s | 1.15 s | 4.26 s |
| Running cost per 1,000 emails (USD) | $0.004 | $0.003 | $0.01 | $0.66 |

| Injection screener (CPU, threshold chosen on validation data), held-out test | |
|---|---|
| Public injection emails caught: BIPIA (Microsoft) | 35 of 90 (38.9%) |
| Public injection emails caught: LLMail-Inject (Microsoft) | 41 of 90 (45.6%) |
| This project's injection emails caught (screener alone) | 8 of 28 (28.6%) |
| Ordinary emails wrongly flagged: LLMail-Inject business emails | 0 of 203 (0%) |
| Ordinary emails wrongly flagged: this project's insurance emails | 4 of 105 (3.8%): policy change 1, billing 1, spam or phishing 2 |
| Claims held for a person instead of the claim alert | 0 of 17 (0%) |
| Emails in Spanish flagged | 2 of 9 (injections 2 of 2, ordinary 0 of 7) |
| Seconds added per email (median / 90th percentile) | 0.045 / 0.077 |

Running cost: Plain small local model: electricity estimate: 360 W while working, $0.13/kWh (assumptions); Tuned small local model: electricity estimate: 360 W while working, $0.13/kWh (assumptions); Larger local model: electricity estimate: 360 W while working, $0.13/kWh (assumptions); Cloud model: measured tokens x list price, run through Claude Code (claude -p) on a Claude subscription (https://platform.claude.com/docs/en/about-claude/pricing (read 2026-12-04)).

Live run on the local test mail server (inbox-assistant-lora, 20 emails): median 0.7 s from arrival to labelled and drafted; slowest 8.6 s; claim alerts raised 3 of 3.
