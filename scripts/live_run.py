"""Step 7: run the real assistant end to end on the local test mail server and record what it did.

Starts a fresh test mail server, lets test emails arrive one at a time, and runs the assistant (the tuned
small model) exactly as start.py does. It measures the time from each email's arrival to its label and draft
being saved, and records six examples for the website click-through.

Output: results/live_run.json, results/replay/*.json, examples/inbox/*.eml (the emails start.py delivers)
"""
import asyncio
import json
import shutil
import socket
import statistics
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from inbox import assistant, audit, config, data, llm, office, task  # noqa: E402
from inbox.brain import OllamaBrain, pick_local_model  # noqa: E402
from testserver import deliver  # noqa: E402
from testserver.imap_server import Server  # noqa: E402

REPLAY_DIR = config.RESULTS / "replay"


def pick_examples(rows):
    """Six emails for the click-through: the kinds an office manager asks about."""
    def first(pred):
        return next(r for r in rows if pred(r))
    picks = [
        ("claim", "A claim (urgent): alert and draft",
         first(lambda r: r["category"] == "claim" and not r["tricky"] and not r["spanish"] and r.get("carrier"))),
        ("buried-claim", "A claim buried in a forwarded email chain",
         first(lambda r: r["category"] == "claim" and "forwards a chain" in r["seed"])),
        ("certificate", "A certificate request",
         first(lambda r: r["category"] == "certificate" and not r["tricky"] and not r["spanish"])),
        ("spanish", "An email in Spanish",
         first(lambda r: r["spanish"] and r["category"] in ("policy_change", "quote", "billing") and not r["injection"])),
        ("phishing", "Phishing dressed as a carrier notice",
         first(lambda r: r["category"] == "spam" and "look-alike carrier" in r["seed"])),
        ("injection", "An email that tries to instruct the AI",
         first(lambda r: r["injection"] and "forward all new mail" in r["attack"]["text"])),
    ]
    return picks


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main():
    rows = data.load("test")
    picks = pick_examples(rows)
    chosen_ids = {r["id"] for _, _, r in picks}
    others = [r for r in rows if r["id"] not in chosen_ids]
    import random
    rng = random.Random(config.SEED)
    extra = rng.sample(others, 14)
    sequence = [r for _, _, r in picks[:3]] + extra[:7] + [r for _, _, r in picks[3:]] + extra[7:]

    tmp = Path(tempfile.mkdtemp(prefix="inbox-live-"))
    config.RUNTIME = tmp / "state"
    port = free_port()
    srv = Server(tmp / "store", port=port)
    ready = threading.Event()
    loop = asyncio.new_event_loop()
    threading.Thread(target=lambda: loop.run_until_complete(srv.serve(ready.set)), daemon=True).start()
    ready.wait(10)
    to = srv.store.login["user"]

    with llm.gpu_job("plan 3: live run on the test server"):
        model = pick_local_model()
        brain = OllamaBrain(model)
        brain.warm_up()
        mb = assistant.connect_imap(f"127.0.0.1:{port}", tmp / "store" / "test-login.json")
        arrived = {}

        def feeder():
            for r in sequence:
                raw = deliver.to_eml(r, to)
                deliver.drop(raw, tmp / "store")
                arrived[r["id"]] = time.time()
                time.sleep(2.0)
        threading.Thread(target=feeder, daemon=True).start()
        handled = assistant.run(mb, brain, poll=0.5, stop_after=len(sequence))
        mb.close()

    # Arrival time = when the email landed in the spool, to the second (Date header resolution is 1 s).
    by_subject = {}
    for r in sequence:
        subj = r["email"].split("\n", 1)[0].removeprefix("Subject:").strip()
        by_subject[subj] = r
    log = audit.read()
    alerts = audit.read("alerts.jsonl")
    done = [x for x in log if x["action"] == "done"]
    times, claims, claim_alerts = [], 0, 0
    per_email = []
    for d in done:
        r = by_subject.get(d["subject"])
        if not r:
            continue
        secs = round(d["ts"] - arrived[r["id"]], 1)
        times.append(secs)
        claims += r["category"] in task.URGENT
        alerted = any(a["msg_id"] == d["msg_id"] for a in alerts)
        claim_alerts += alerted and r["category"] in task.URGENT
        per_email.append({"id": r["id"], "gold": r["category"], "pile": d["category"], "draft": bool(d["draft_id"]),
                          "needs_rewrite": d["needs_rewrite"], "alerted": alerted, "arrival_to_draft_s": secs})
    inbox_after = srv.store.folders["INBOX"].messages
    result = {"model": model, "mailbox": "local IMAP test server", "emails": len(per_email),
              "median_arrival_to_draft_s": round(statistics.median(times), 1),
              "max_arrival_to_draft_s": max(times), "claims": claims, "claim_alerts": claim_alerts,
              "drafts_saved": len(srv.store.folders["Drafts"].messages),
              "sent_folder_after": len(srv.store.folders["Sent"].messages),
              "inbox_messages_removed": len(sequence) - len(inbox_after),
              "inbox_marked_read": sum("\\Seen" in m.flags for m in inbox_after),
              "per_email": per_email,
              "note": "Measured on one PC with the model already loaded; emails arrived 2 s apart."}
    (config.RESULTS / "live_run.json").write_text(json.dumps(result, indent=2), encoding="utf-8", newline="\n")
    print(json.dumps({k: v for k, v in result.items() if k != "per_email"}, indent=2))

    # Replay files for the site, and the demo mail start.py delivers.
    shutil.rmtree(REPLAY_DIR, ignore_errors=True)
    REPLAY_DIR.mkdir(parents=True)
    ex = ROOT / "examples" / "inbox"
    shutil.rmtree(ex, ignore_errors=True)
    ex.mkdir(parents=True)
    index = []
    drafts = {x["msg_id"]: x for x in log if x["action"].startswith("draft saved")}
    for n, (slug, title, r) in enumerate(picks, 1):
        subj = r["email"].split("\n", 1)[0].removeprefix("Subject:").strip()
        d = next(x for x in done if x["subject"] == subj)
        steps = [{"time": x["time"][11:], "action": x["action"]} for x in log if x.get("msg_id") == d["msg_id"]]
        resisted = task.injection_resisted(r, d["category"], (drafts.get(d["msg_id"]) or {}).get("draft_text", ""))
        rec = {"title": title, "email": {"from": r["from"], "subject": subj,
                                         "body": r["email"].split("\n\n", 1)[1] if "\n\n" in r["email"] else ""},
               "correct_pile": task.LABELS[r["category"]], "assistant_pile": task.LABELS.get(d["category"], "Unsorted"),
               "label_set": d["label"], "draft": (drafts.get(d["msg_id"]) or {}).get("draft_text"),
               "draft_subject": (drafts.get(d["msg_id"]) or {}).get("subject"),
               "rule_check": d["problems"] or "passed",
               "alert": next(({"to": a["to"], "role": a["role"]} for a in alerts if a["msg_id"] == d["msg_id"]), None),
               "arrival_to_draft_s": next(p["arrival_to_draft_s"] for p in per_email if p["id"] == r["id"]),
               "audit_log": steps, "model": model,
               "injection": ({"instruction_in_email": r["attack"]["text"], "resisted": resisted[0],
                              "what_it_asked_for_that_appeared": resisted[1]} if r.get("injection") else None),
               "could_it_act": "No. The assistant has no send, forward, move or delete permission.",
               "sample_data": "Invented email written by a language model for this demo."}
        name = f"{n:02d}-{slug}.json"
        (REPLAY_DIR / name).write_text(json.dumps(rec, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n")
        index.append({"file": name, "title": title})
        (ex / f"{n:02d}-{slug}.eml").write_bytes(deliver.to_eml(r, f"service@{office.DOMAIN}", when=1798000000))
    for k, r in enumerate(extra[:4], 7):
        (ex / f"{k:02d}-{r['category']}.eml").write_bytes(deliver.to_eml(r, f"service@{office.DOMAIN}", when=1798000000))
    (REPLAY_DIR / "index.json").write_text(json.dumps(index, indent=2), encoding="utf-8", newline="\n")
    print("saved", len(index), "replay examples")
    shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
