"""Step 2: turn the training emails into fine-tuning examples.

Each example is the exact chat DSPy sends the model (plain instructions + the email) followed by the answer
we want: the right pile and the teacher's checked reply. Training on the same prompt the model sees at test
time means the fine-tuned and plain models are compared on equal terms.

Uses train and val emails only, never test. Output: data/finetune.jsonl
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import dspy  # noqa: E402

from inbox import config, data, task  # noqa: E402


def main():
    sig = task.make_program().signature
    adapter = dspy.ChatAdapter()
    n = skipped = 0
    with open(config.DATA / "finetune.jsonl", "w", encoding="utf-8", newline="\n") as f:
        for split in ("train", "val"):
            for r in data.load(split):
                if task.reply_checks(r["category"], r["email"], r.get("reply", "")):
                    skipped += 1   # never teach a reply that breaks an office rule
                    continue
                msgs = adapter.format(sig, demos=[], inputs={"email": r["email"]})
                answer = adapter.format_assistant_message_content(sig, {"category": r["category"],
                                                                        "reply": r.get("reply", "")})
                f.write(json.dumps({"id": r["id"], "messages": msgs + [{"role": "assistant", "content": answer}]},
                                   ensure_ascii=False) + "\n")
                n += 1
    print(f"wrote {n} examples to data/finetune.jsonl ({skipped} skipped: teacher reply broke a rule)")


if __name__ == "__main__":
    main()
