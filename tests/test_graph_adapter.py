"""The Microsoft 365 adapter against a fake Graph service (shapes follow the Graph v1.0 docs).

This proves the adapter only makes the allowed calls and builds them correctly. It does NOT prove it works
against real Microsoft 365: that needs a test mailbox (see docs/graph-setup.md). Until then the adapter is
marked "not yet verified".
"""
import pytest

from inbox import assistant
from inbox.mailbox.graph import GraphMailbox
from inbox.mailbox.imap import Refused


class FakeGraph:
    def __init__(self):
        self.calls = []
        self.messages = {
            "M1": {"id": "M1", "subject": "Tree on the shop roof", "categories": [],
                   "from": {"emailAddress": {"name": "Pat Client", "address": "pat@example.com"}},
                   "toRecipients": [{"emailAddress": {"address": "service@marlowfinch.example.com"}}],
                   "receivedDateTime": "2026-12-04T15:00:00Z", "internetMessageId": "<m1@example.com>",
                   "body": {"contentType": "text", "content": "A tree fell on our roof."}, "hasAttachments": False},
            "M2": {"id": "M2", "subject": "old", "categories": ["AI-Processed"]},
        }
        self.drafts = {}

    def __call__(self, method, url, body):
        path = url.split("/v1.0", 1)[1].split("?", 1)[0]
        self.calls.append((method, path, body))
        if method == "GET" and path.endswith("/mailFolders/inbox/messages"):
            return {"value": list(self.messages.values())}
        if method == "GET":
            return self.messages[path.rsplit("/", 1)[1]]
        if method == "PATCH":
            mid = path.rsplit("/", 1)[1]
            (self.drafts if mid in self.drafts else self.messages)[mid].update(body)
            return {}
        if method == "POST" and path.endswith("/createReply"):
            self.drafts["D1"] = {"id": "D1", "isDraft": True}
            return self.drafts["D1"]
        if method == "POST":
            self.drafts["D2"] = dict(body, id="D2")
            return self.drafts["D2"]
        raise AssertionError(f"unexpected {method} {path}")


class Brain:
    name = "stand-in"

    def __call__(self, text):
        return {"category": "claim", "raw_category": "claim", "seconds": 0.0,
                "reply": "Evan Sorensen will call you back within one business day.\nMarlow & Finch Client Service"}


def test_graph_loop(tmp_path, monkeypatch):
    from inbox import config
    monkeypatch.setattr(config, "RUNTIME", tmp_path)
    g = FakeGraph()
    mb = GraphMailbox("client-id", transport=g)
    assert mb.unprocessed() == ["M1"]
    recs = assistant.run(mb, Brain(), once=True)
    assert len(recs) == 1 and recs[0]["draft_id"] == "D1"
    assert "AI-Claim-URGENT" in g.messages["M1"]["categories"]
    assert g.drafts["D1"]["body"]["content"].startswith("Evan Sorensen")
    methods = {(m, p.split("/messages")[-1].split("/")[-1] if "/" in p else p) for m, p, _ in g.calls}
    assert all(m in ("GET", "PATCH", "POST") for m, _ in methods)
    assert not any(p.endswith(("/send", "/reply", "/forward", "/move")) for _, p, _ in g.calls)
    assert mb.unprocessed() == []                                   # handled once, not again


def test_shared_mailbox_path():
    g = FakeGraph()
    mb = GraphMailbox("client-id", mailbox="service@marlowfinch.example.com", transport=g)
    mb.unprocessed()
    assert g.calls[0][1].startswith("/users/service%40marlowfinch.example.com/")


def test_cannot_patch_body_of_received_mail():
    mb = GraphMailbox("client-id", transport=FakeGraph())
    with pytest.raises(Refused):
        mb._request("PATCH", "/messages/M1", {"body": {"content": "changed"}})


def test_not_marked_verified():
    assert GraphMailbox.verified is False
