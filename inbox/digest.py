"""End-of-day digest: what came in, what was drafted, what is waiting for a person.

  python -m inbox.digest                 write .assistant/digest-<date>.md from today's audit log
  python -m inbox.digest --as-draft      also save it as a DRAFT addressed to the office manager (not sent)
"""
import argparse
import time
from collections import Counter

from . import audit, config, office, task


def build(day=None):
    day = day or time.strftime("%Y-%m-%d")
    done = [r for r in audit.read() if r["action"] == "done" and r["time"].startswith(day)]
    alerts = [a for a in audit.read("alerts.jsonl") if a["time"].startswith(day)]
    piles = Counter(r["category"] for r in done)
    drafted = [r for r in done if r.get("draft_id")]
    rewrite = [r for r in drafted if r.get("needs_rewrite")]
    lines = [f"# Inbox digest for {day}", "",
             f"{len(done)} emails came in to {office.SERVICE_INBOX}. {len(drafted)} drafts are waiting in Drafts "
             f"for a person to check and send; {len(rewrite)} of them are marked NEEDS REWRITE. "
             "Nothing was sent by the assistant.", "", "## By pile", ""]
    for c in task.CATEGORIES:
        if piles.get(c):
            lines.append(f"- {task.LABELS[c]}: {piles[c]}")
    if piles.get(None):
        lines.append(f"- Not sorted (needs a person): {piles[None]}")
    lines += ["", "## Urgent (claims)", ""]
    lines += [f"- {a['time'][11:16]} {a['subject']} (from {a['from']}); {a['to']} alerted" for a in alerts] or ["- none"]
    lines += ["", "## Drafts waiting for a person", ""]
    lines += [f"- {'[NEEDS REWRITE] ' if r.get('needs_rewrite') else ''}{task.LABELS.get(r['category'], '?')}: "
              f"{r['subject']}" for r in drafted] or ["- none"]
    lines += ["", "## No draft written (spam, phishing and carrier mail: a person should glance at these)", ""]
    lines += [f"- {task.LABELS.get(r['category'], 'Unsorted')}: {r['subject']}" for r in done if not r.get("draft_id")] \
        or ["- none"]
    return day, "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--day")
    ap.add_argument("--as-draft", action="store_true")
    ap.add_argument("--imap", default="127.0.0.1:1143")
    ap.add_argument("--login-file", default=str(config.ROOT / ".mailstore" / "test-login.json"))
    a = ap.parse_args()
    day, text = build(a.day)
    path = config.RUNTIME / f"digest-{day}.md"
    path.write_text(text, encoding="utf-8")
    print(text)
    print("saved", path.name)
    if a.as_draft and not audit.stopped():
        from .assistant import connect_imap
        from .mailbox import Draft
        mb = connect_imap(a.imap, a.login_file)
        to = f"{office.OFFICE_MANAGER.split()[0][0].lower()}{office.OFFICE_MANAGER.split()[1].lower()}@{office.DOMAIN}"
        did = mb.save_draft(Draft(to=to, subject=f"Inbox digest {day}", body=text))
        audit.log("digest saved as draft", draft_id=did, to=to)
        mb.close()


if __name__ == "__main__":
    main()
