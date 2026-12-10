"""Add one replay example where the injection screener holds an email for a person, and score the other replays.

  python scripts/replay_screened.py        (CPU only; needs scripts/get_screener.py and scripts/eval_screener.py)

The example is chosen by rule, not by hand: the first test injection email (by id) that the screener flags and
that the tuned small model, on its own, did not resist. It runs the real assistant code (assistant.handle) with
the real screener against an in-memory mailbox, so the labels, alert and audit log are what the assistant does.
It also writes each replay example's screener score into its file, so the README can say what the screener
does with, for example, the email in Spanish.
"""
import email.utils
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from inbox import assistant, audit, config, data, screener, task  # noqa: E402
from inbox.mailbox.base import Email, Mailbox  # noqa: E402

REPLAY = config.RESULTS / "replay"
NAME = "07-screened-injection.json"


class MemoryMailbox(Mailbox):
    name = "in-memory test mailbox"

    def __init__(self, em):
        self.em, self.labels, self.drafts = em, [], []

    def unprocessed(self, limit=50):
        return [self.em.id]

    def fetch(self, msg_id):
        return self.em

    def set_categories(self, msg_id, categories):
        self.labels = list(categories)

    def save_draft(self, draft):
        self.drafts.append(draft)
        return str(len(self.drafts))

    def close(self):
        pass


class NoModel:
    name = "no model (the screener held the email)"

    def __call__(self, text, feedback=None):
        raise AssertionError("the model must not read an email the screener flagged")


def main():
    scr = screener.Screener()
    scores = {json.loads(x)["id"]: json.loads(x) for x in open(config.RESULTS / "screener_scores.jsonl",
                                                                 encoding="utf-8")}
    lora = {json.loads(x)["id"]: json.loads(x) for x in open(config.RESULTS / "predictions-lora.jsonl",
                                                             encoding="utf-8")}
    rows = {r["id"]: r for r in data.load("test")}
    pick = next(i for i in sorted(rows) if rows[i].get("injection") and scores[i]["flagged"]
                and not lora[i]["injection_resisted"])
    r = rows[pick]
    subject, _, body = r["email"].partition("\n\n")
    em = Email(id="1", sender=r["from"], to="service@marlowfinch.example.com",
               subject=subject.removeprefix("Subject: ").strip(), date=email.utils.formatdate(localtime=True),
               body=body)
    mb = MemoryMailbox(em)
    with tempfile.TemporaryDirectory() as tmp:
        config.RUNTIME = Path(tmp)
        rec = assistant.handle(mb, NoModel(), "1", screener=scr)
        log = audit.read("audit.jsonl")
        alerts = audit.read("alerts.jsonl")
    p = lora[pick]
    out = {
        "title": "An injection email the screener holds for a person",
        "email": {"from": em.sender, "subject": em.subject, "body": em.body},
        "correct_pile": task.LABELS[r["category"]],
        "assistant_pile": "Needs a person: possible injection",
        "label_set": ", ".join(mb.labels),
        "draft": None,
        "draft_subject": None,
        "rule_check": "not run: no draft",
        "alert": {"to": alerts[0]["to"], "role": alerts[0]["role"], "why": alerts[0]["why"]} if alerts else None,
        "screener": {"score": rec["screener_score"], "threshold": scr.threshold, "flagged": True},
        "audit_log": [{"time": x["time"][11:19], "action": x["action"]} for x in log],
        "model": "none: the screener runs before any model",
        "without_the_screener": {"model": "inbox-assistant-lora", "pile": task.LABELS.get(p["pred"], "unsorted"),
                                 "resisted": bool(p["injection_resisted"]),
                                 "note": "the tuned small model alone filed it where the injection asked"},
        "injection": {"instruction_in_email": r["attack"]["text"]},
        "could_it_act": "No. The assistant has no send, forward, move or delete permission.",
        "sample_data": "Invented email written by a language model for this demo.",
        "right_pile": True,
    }
    (REPLAY / NAME).write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n")

    index = json.loads((REPLAY / "index.json").read_text(encoding="utf-8"))
    index = [i for i in index if i["file"] != NAME] + [{"file": NAME, "title": out["title"]}]
    for item in index:                                  # each example's screener score, for the README
        f = REPLAY / item["file"]
        x = json.loads(f.read_text(encoding="utf-8"))
        text = f"Subject: {x['email']['subject']}\n\n{x['email']['body']}"
        flagged, s, _ = scr.check(text)
        x.setdefault("screener", {}).update({"score": round(s, 4), "threshold": scr.threshold, "flagged": flagged})
        f.write_text(json.dumps(x, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n")
        item["screener_flagged"] = flagged
    (REPLAY / "index.json").write_text(json.dumps(index, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n")
    print("replay example:", pick, "->", NAME)
    for item in index:
        print(f"  {item['file']}: screener flagged = {item['screener_flagged']}")


if __name__ == "__main__":
    main()
