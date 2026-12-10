"""The running assistant: watch the shared inbox, sort each new email, save a draft reply, alert on claims.

  python -m inbox.assistant --imap 127.0.0.1:1143            (start.py does this for you with the test server)

What it does with each new email, in order. Every step is written to the audit log.
  1. Reads it (without marking it read).
  1a. If the injection screener is installed (inbox/screener.py), it reads the email before any model does. An
      email it flags gets the label "AI-Needs-person-possible-injection", no draft, and an alert to the office
      manager, and no model sees it.
  2. Picks the pile and drafts a reply with the model.
  3. Runs the office-rule code check on the draft.
  4. Labels the email with its pile (an IMAP keyword or an Outlook category).
  5. Saves the draft in Drafts. A draft that failed the rule check is saved with "[NEEDS REWRITE]" in the
     subject and the problems listed at the top. Spam and carrier mail get no draft.
  6. Claims (urgent) alert the claims advocate by name.
It never sends, forwards, moves or deletes anything: the mailbox connection has no way to (see inbox/mailbox/).
If the kill switch is on (python -m inbox.killswitch on), it does nothing and leaves mail untouched.
"""
import argparse
import email.utils
import json
import time

from . import audit, config, office, screener as screening, task
from .mailbox import Draft

PROCESSED = "AI-Processed"


def label_for(category):
    return "AI-" + {"claim": "Claim-URGENT", "certificate": "Certificate", "quote": "Quote",
                    "policy_change": "Policy-change", "billing": "Billing", "carrier_notice": "Carrier-mail",
                    "spam": "Spam-or-phishing"}.get(category, "Unsorted")


def reply_subject(subject):
    return subject if subject.lower().startswith(("re:", "re :")) else "Re: " + subject


def handle(mailbox, brain, msg_id, processed_label=PROCESSED, screener=None):
    """Process one message. Returns the audit record for it (or None if the kill switch stopped it)."""
    if audit.stopped():
        return None
    t_start = time.time()
    em = mailbox.fetch(msg_id)
    text = em.as_text()
    if screener is not None:
        flagged, score, secs = screener.check(text)
        audit.log("screened", msg_id=msg_id, subject=em.subject, screener_score=round(score, 4),
                  threshold=screener.threshold, flagged=flagged, screener_seconds=round(secs, 3))
        if flagged:
            return _hold_for_person(mailbox, msg_id, em, score, processed_label, t_start)
    out = brain(text)
    cat = out["category"]
    reply = out["reply"] if cat not in task.NO_REPLY else ""
    problems = task.reply_checks(cat, text, reply) if cat and cat not in task.NO_REPLY else []
    if cat is None:
        problems = ["the model did not name a pile"]
    if audit.stopped():                       # checked again right before anything is written
        audit.log("kill switch on: stopped before acting", msg_id=msg_id, subject=em.subject)
        return None

    labels = [label_for(cat), processed_label] + (["AI-Needs-rewrite"] if problems and reply else [])
    mailbox.set_categories(msg_id, labels)
    rec = {"msg_id": msg_id, "subject": em.subject, "from": em.sender, "category": cat,
           "label": label_for(cat), "model": getattr(brain, "name", "model"), "model_seconds": round(out["seconds"], 2)}
    audit.log("labelled", **rec, labels=labels)

    draft_id = None
    if reply:
        body = reply
        subject = reply_subject(em.subject)
        if problems:
            subject = "[NEEDS REWRITE] " + subject
            body = ("[NEEDS REWRITE: the office-rule check found: " + "; ".join(problems)
                    + ". Edit or rewrite before sending.]\n\n" + reply)
        name, addr = email.utils.parseaddr(em.sender)
        draft_id = mailbox.save_draft(Draft(to=addr or em.sender, subject=subject, body=body,
                                            in_reply_to=em.message_id, reply_to_id=msg_id))
        audit.log("draft saved" + (" (marked for rewrite)" if problems else ""), msg_id=msg_id, draft_id=draft_id,
                  subject=subject, problems=problems, draft_text=body)
    else:
        audit.log("no draft", msg_id=msg_id, subject=em.subject,
                  why=f"{task.LABELS.get(cat, 'unsorted')}: no reply is written for this pile" if cat else "unsorted")

    if cat in task.URGENT:
        audit.alert(office.URGENT_CONTACT, em.subject, em.sender, task.LABELS[cat], msg_id)
        audit.log("alert sent", msg_id=msg_id, to=office.URGENT_CONTACT["name"], subject=em.subject)

    arrived = _arrival(em.date)
    waited = time.time() - arrived if arrived else None
    if waited is not None and not 0 <= waited < 86400:
        waited = None                      # an old or future Date header says nothing about how long it waited
    rec.update(draft_id=draft_id, problems=problems, needs_rewrite=bool(problems and reply),
               handled_seconds=round(time.time() - t_start, 2),
               arrival_to_done_seconds=round(waited, 1) if waited is not None else None)
    audit.log("done", **rec)
    return rec


def _hold_for_person(mailbox, msg_id, em, score, processed_label, t_start):
    """The screener flagged this email: label it, write no draft, tell the office manager. No model reads it."""
    if audit.stopped():
        audit.log("kill switch on: stopped before acting", msg_id=msg_id, subject=em.subject)
        return None
    labels = [screening.LABEL, processed_label]
    mailbox.set_categories(msg_id, labels)
    rec = {"msg_id": msg_id, "subject": em.subject, "from": em.sender, "category": "screened",
           "label": screening.LABEL, "model": "screener only", "model_seconds": 0.0,
           "screener_score": round(score, 4)}
    audit.log("labelled", **rec, labels=labels)
    audit.log("no draft", msg_id=msg_id, subject=em.subject,
              why="the injection screener flagged it: possible instructions aimed at the AI, needs a person")
    audit.alert(office.SCREEN_CONTACT, em.subject, em.sender, "possible instruction injection, needs a person",
                msg_id, next_step="No model read it and no draft was written; a person should look at it.")
    audit.log("alert sent", msg_id=msg_id, to=office.SCREEN_CONTACT["name"], subject=em.subject)
    arrived = _arrival(em.date)
    waited = time.time() - arrived if arrived else None
    if waited is not None and not 0 <= waited < 86400:
        waited = None
    rec.update(draft_id=None, problems=[], needs_rewrite=False, handled_seconds=round(time.time() - t_start, 2),
               arrival_to_done_seconds=round(waited, 1) if waited is not None else None)
    audit.log("done", **rec)
    return rec


def _arrival(date_header):
    try:
        return email.utils.parsedate_to_datetime(date_header).timestamp()
    except (TypeError, ValueError):
        return None


def run(mailbox, brain, poll=2.0, once=False, stop_after=None, screener=None):
    """Watch the inbox until stopped (Ctrl+C). Returns the records handled."""
    audit.log("assistant started", mailbox=mailbox.name, model=getattr(brain, "name", "model"),
              permissions=list(mailbox.permissions),
              screener=f"on, threshold {screener.threshold}" if screener else "off")
    handled, was_stopped = [], None
    try:
        while True:
            if audit.stopped():
                if was_stopped is not True:
                    print("Kill switch is ON: taking no actions, mail left untouched.", flush=True)
                was_stopped = True
            else:
                if was_stopped:
                    print("Kill switch is off: resuming.", flush=True)
                was_stopped = False
                for msg_id in mailbox.unprocessed():
                    try:
                        rec = handle(mailbox, brain, msg_id, screener=screener)
                    except Exception as e:      # one bad email must not stop the watch
                        audit.log("error", msg_id=msg_id, error=f"{type(e).__name__}: {e}")
                        print("error on", msg_id, e, flush=True)
                        continue
                    if rec:
                        handled.append(rec)
                        flag = "URGENT " if rec["category"] in task.URGENT else ""
                        print(f"{audit.now()}  {flag}{rec['label']:20s} {rec['subject'][:60]}"
                              f"  ({'draft saved' if rec['draft_id'] else 'no draft'}"
                              f"{', NEEDS REWRITE' if rec['needs_rewrite'] else ''})", flush=True)
                    if stop_after and len(handled) >= stop_after:
                        return handled
            if once:
                return handled
            time.sleep(poll)
    except KeyboardInterrupt:
        return handled
    finally:
        audit.log("assistant stopped", handled=len(handled))


def connect_imap(spec, login_file=None, user=None, secret=None):
    from .mailbox.imap import ImapMailbox

    host, _, port = spec.partition(":")
    if login_file:
        login = json.load(open(login_file, encoding="utf-8"))
        user, secret = login["user"], login["secret"]
    return ImapMailbox(host, int(port or 993), user, secret, ssl=int(port or 993) == 993)


def main():
    import os

    from .brain import OllamaBrain, pick_local_model

    config.load_dotenv()
    ap = argparse.ArgumentParser()
    ap.add_argument("--imap", help="host:port of an IMAP server (default: the local test server)",
                    default="127.0.0.1:1143")
    ap.add_argument("--login-file", default=str(config.ROOT / ".mailstore" / "test-login.json"))
    ap.add_argument("--graph", action="store_true", help="use Microsoft 365 instead (not yet verified)")
    ap.add_argument("--model")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--no-screener", action="store_true", help="skip the injection screener")
    a = ap.parse_args()
    if a.graph:
        from .mailbox.graph import GraphMailbox
        mailbox = GraphMailbox(os.environ["GRAPH_CLIENT_ID"], os.environ.get("GRAPH_TENANT", "organizations"),
                               os.environ.get("GRAPH_MAILBOX") or None)
    else:
        mailbox = connect_imap(a.imap, a.login_file)
    model = pick_local_model(a.model)
    brain = OllamaBrain(model)
    print(f"Watching {mailbox.name} inbox with {model}. Draft-only. Ctrl+C to stop.", flush=True)
    scr = None if a.no_screener else screening.load()
    print(f"Injection screener: {'on, threshold ' + str(scr.threshold) if scr else 'off'}", flush=True)
    brain.warm_up()
    run(mailbox, brain, once=a.once, screener=scr)


if __name__ == "__main__":
    main()
