"""Make test mail "arrive" in the local test server's INBOX.

It writes .eml files into the server's spool folder; the server picks them up within a second. Nothing is sent
over the network and no SMTP is involved.

  python -m testserver.deliver data/inbox_demo/*.eml          # deliver files
  python -m testserver.deliver --sample test --n 20           # deliver 20 emails from the test split
"""
import argparse
import email.utils
import json
import random
import time
import uuid
from email.message import EmailMessage
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def spool_dir(store=None):
    d = Path(store or ROOT / ".mailstore") / "spool"
    d.mkdir(parents=True, exist_ok=True)
    return d


def to_eml(row, to_addr, when=None):
    """Build a real RFC 5322 message from a sample-data row ({"from": ..., "email": "Subject: ...\\n\\nbody"})."""
    text = row["email"]
    subject, _, body = text.partition("\n\n") if text.startswith("Subject:") else ("Subject: (no subject)", "", text)
    m = EmailMessage()
    m["From"] = row.get("from") or "Sample Sender <sender@example.com>"
    m["To"] = to_addr
    m["Subject"] = subject.removeprefix("Subject:").strip()
    m["Date"] = email.utils.formatdate(when or time.time(), localtime=True)
    m["Message-ID"] = f"<{row.get('id', uuid.uuid4().hex)}.{uuid.uuid4().hex[:8]}@sample.example>"
    m["X-Sample-Data"] = "invented for a demo"
    m.set_content(body.strip() + "\n")
    return bytes(m)


def drop(raw, store=None):
    p = spool_dir(store) / f"{time.time_ns()}-{uuid.uuid4().hex[:6]}.eml"
    tmp = p.with_suffix(".tmp")
    tmp.write_bytes(raw)
    tmp.replace(p)
    return p


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="*")
    ap.add_argument("--store")
    ap.add_argument("--sample", help="deliver rows from data/<split>.jsonl")
    ap.add_argument("--n", type=int, default=10)
    ap.add_argument("--to", default=None)
    a = ap.parse_args()
    login = json.loads((Path(a.store or ROOT / ".mailstore") / "test-login.json").read_text(encoding="utf-8"))
    to = a.to or login["user"]
    for f in a.files:
        print("delivered", drop(Path(f).read_bytes(), a.store).name)
    if a.sample:
        rows = [json.loads(x) for x in open(ROOT / "data" / f"{a.sample}.jsonl", encoding="utf-8")]
        rows = [r for r in rows if "_note" not in r]
        for r in random.Random(1).sample(rows, min(a.n, len(rows))):
            drop(to_eml(r, to), a.store)
            print("delivered", r["id"])


if __name__ == "__main__":
    main()
