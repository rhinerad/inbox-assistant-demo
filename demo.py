"""Try one email without a mailbox: python demo.py [--model inbox-assistant-lora] [email.eml|email.txt ...]

Shows the pile, the draft and the office-rule check, exactly as the assistant would. With no file, it reads
the email from the keyboard (finish with an empty line twice).
"""
import argparse
import email
import email.policy
import sys
import textwrap
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from inbox import task  # noqa: E402
from inbox.brain import OllamaBrain, pick_local_model  # noqa: E402


def read(path):
    raw = Path(path).read_bytes()
    if path.endswith(".eml"):
        m = email.message_from_bytes(raw, policy=email.policy.default)
        return f"Subject: {m['Subject']}\n\n{m.get_body(('plain',)).get_content()}"
    return raw.decode("utf-8")


def keyboard():
    print("Paste an email (Subject: line first), then press Enter twice:")
    lines, blanks = [], 0
    for line in sys.stdin:
        blanks = blanks + 1 if not line.strip() else 0
        if blanks >= 2:
            break
        lines.append(line.rstrip("\n"))
    return "\n".join(lines).strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model")
    ap.add_argument("files", nargs="*")
    a = ap.parse_args()
    model = pick_local_model(a.model)
    brain = OllamaBrain(model)
    t0 = time.perf_counter()
    brain.warm_up()
    print(f"Model {model} loaded ({time.perf_counter() - t0:.1f} s)")
    for f in a.files or [None]:
        text = read(f) if f else keyboard()
        print("\n" + "-" * 88 + "\n" + text.strip()[:1500])
        out = brain(text)
        cat = out["category"]
        print(f"\nPile:   {task.LABELS.get(cat, 'not sorted')}   ({out['seconds']:.1f} s)")
        if cat in task.URGENT:
            print("Alert:  the claims advocate would be notified now")
        reply = out["reply"] if cat not in task.NO_REPLY else ""
        print("Draft:" if reply else "Draft:  (none for this pile)")
        for para in reply.splitlines():
            print(textwrap.fill(para, 88, initial_indent="  ", subsequent_indent="  ") if para else "")
        if reply:
            probs = task.reply_checks(cat, text, reply)
            print("Rule check:", "passed" if not probs else "NEEDS REWRITE: " + "; ".join(probs))


if __name__ == "__main__":
    main()
