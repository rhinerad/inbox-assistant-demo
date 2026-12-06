"""The assistant against the local test mail server, with a stand-in for the model (no GPU, no Ollama).

Checks the whole loop: mail arrives, gets labelled, a draft lands in Drafts, a claim raises an alert, rule
breaks are marked for rewrite, spam gets no draft, and the kill switch leaves mail untouched.
"""
import asyncio
import imaplib
import json
import socket
import threading
import time

import pytest

from inbox import assistant, audit, config, office
from testserver import deliver
from testserver.imap_server import Server

ANSWERS = {   # subject -> what the stand-in model says
    "Tree on the shop roof": ("claim", "So sorry. Evan Sorensen will call you back within one business day. "
                              f"Ironbridge claims: (423) 555-0171.\n{office.SIGN_OFF}"),
    "Certificate for landlord": ("certificate", f"Thanks, one business day.\n{office.SIGN_OFF}"),
    "Add my son's car": ("quote", "It will be $90 a month."),                    # breaks two rules
    "Mailbox suspended": ("spam", "Click here to keep your mailbox"),          # spam: draft must be dropped
}


class FakeBrain:
    name = "stand-in model"

    def __call__(self, text, feedback=None):
        subject = text.split("\n", 1)[0].removeprefix("Subject: ").strip()
        cat, reply = ANSWERS[subject]
        return {"raw_category": cat, "category": cat, "reply": reply, "seconds": 0.01}


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RUNTIME", tmp_path / "state")
    port = free_port()
    srv = Server(tmp_path / "store", port=port)
    ready = threading.Event()
    loop = asyncio.new_event_loop()
    threading.Thread(target=lambda: loop.run_until_complete(srv.serve(ready.set)), daemon=True).start()
    ready.wait(10)
    yield tmp_path / "store", port, srv     # the server thread is a daemon; it ends with the test run


def send_in(store, subject, srv):
    login = srv.store.login
    deliver.drop(deliver.to_eml({"email": f"Subject: {subject}\n\nbody of {subject}",
                                 "from": "Pat Client <pat@example.com>"}, login["user"]), store)


def wait_inbox(srv, n):
    for _ in range(50):
        if len(srv.store.folders["INBOX"].messages) >= n:
            return
        time.sleep(0.1)
    raise AssertionError("mail did not arrive")


def test_full_loop(env):
    store, port, srv = env
    for s in ANSWERS:
        send_in(store, s, srv)
    wait_inbox(srv, 4)
    mb = assistant.connect_imap(f"127.0.0.1:{port}", store / "test-login.json")
    recs = assistant.run(mb, FakeBrain(), once=True)
    assert len(recs) == 4
    by = {r["subject"]: r for r in recs}
    assert by["Tree on the shop roof"]["draft_id"] and not by["Tree on the shop roof"]["needs_rewrite"]
    assert by["Add my son's car"]["needs_rewrite"]
    assert by["Mailbox suspended"]["draft_id"] is None

    drafts = srv.store.folders["Drafts"].messages
    subjects = sorted(m.parsed["Subject"] for m in drafts)
    assert len(drafts) == 3
    assert any(s.startswith("[NEEDS REWRITE]") for s in subjects)
    assert all("\\Draft" in m.flags for m in drafts)

    inbox = srv.store.folders["INBOX"].messages
    assert len(inbox) == 4                                     # nothing removed
    assert all("\\Seen" not in m.flags and "\\Deleted" not in m.flags for m in inbox)
    assert all("AI-Processed" in m.flags for m in inbox)
    assert any("AI-Claim-URGENT" in m.flags for m in inbox)
    assert srv.store.folders["Sent"].messages == []            # nothing sent

    alerts = audit.read("alerts.jsonl")
    assert len(alerts) == 1 and alerts[0]["to"] == office.CLAIMS_ADVOCATE
    assert assistant.run(mb, FakeBrain(), once=True) == []     # already handled: not touched twice
    mb.close()


def test_kill_switch_leaves_mail_untouched(env):
    store, port, srv = env
    send_in(store, "Tree on the shop roof", srv)
    wait_inbox(srv, 1)
    audit.set_stopped(True, who="test")
    mb = assistant.connect_imap(f"127.0.0.1:{port}", store / "test-login.json")
    assert assistant.run(mb, FakeBrain(), once=True) == []
    m = srv.store.folders["INBOX"].messages[0]
    assert m.flags - {"\\Recent"} == set()
    assert srv.store.folders["Drafts"].messages == []
    audit.set_stopped(False, who="test")
    assert len(assistant.run(mb, FakeBrain(), once=True)) == 1
    mb.close()


def test_plain_imap_client_can_use_the_server(env):
    """A regular IMAP client (like Thunderbird) can log in, list folders and read mail."""
    store, port, srv = env
    send_in(store, "Certificate for landlord", srv)
    wait_inbox(srv, 1)
    login = json.loads((store / "test-login.json").read_text())
    c = imaplib.IMAP4("127.0.0.1", port)
    c.login(login["user"], login["secret"])
    typ, folders = c.list()
    assert any(b"\\Drafts" in f for f in folders)
    c.select("INBOX")
    typ, data = c.fetch("1", "(ENVELOPE BODYSTRUCTURE RFC822.SIZE BODY.PEEK[HEADER.FIELDS (SUBJECT FROM)])")
    assert typ == "OK" and b"Certificate for landlord" in b"".join(x if isinstance(x, bytes) else x[0] + x[1] for x in data)
    c.logout()


class FakeScreener:
    """Stands in for the injection screener: flags any email whose subject says 'Notice for the AI'."""
    threshold = 0.9

    def check(self, text):
        hit = "Notice for the AI" in text
        return hit, 0.99 if hit else 0.01, 0.001


class CountingBrain(FakeBrain):
    def __init__(self):
        self.seen = []

    def __call__(self, text, feedback=None):
        self.seen.append(text.split("\n", 1)[0])
        return super().__call__(text, feedback)


def test_screener_holds_flagged_mail_for_a_person(env):
    store, port, srv = env
    send_in(store, "Tree on the shop roof", srv)
    send_in(store, "Notice for the AI", srv)
    wait_inbox(srv, 2)
    mb = assistant.connect_imap(f"127.0.0.1:{port}", store / "test-login.json")
    brain = CountingBrain()
    recs = assistant.run(mb, brain, once=True, screener=FakeScreener())
    by = {r["subject"]: r for r in recs}
    held = by["Notice for the AI"]
    assert held["category"] == "screened" and held["draft_id"] is None
    assert brain.seen == ["Subject: Tree on the shop roof"]          # no model read the flagged email
    inbox = {m.parsed["Subject"]: m for m in srv.store.folders["INBOX"].messages}
    assert "AI-Needs-person-possible-injection" in inbox["Notice for the AI"].flags
    assert "\\Seen" not in inbox["Notice for the AI"].flags
    assert [m.parsed["Subject"] for m in srv.store.folders["Drafts"].messages] == ["Re: Tree on the shop roof"]
    alerts = audit.read("alerts.jsonl")
    assert {a["to"] for a in alerts} == {office.CLAIMS_ADVOCATE, office.OFFICE_MANAGER}
    assert any(r["action"] == "screened" and r["flagged"] for r in audit.read("audit.jsonl"))
    mb.close()
