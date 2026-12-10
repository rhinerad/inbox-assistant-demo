"""The assistant must have no way to send, forward, move or delete mail. Checked two ways:

1. By reading the source: nothing the assistant runs imports a mail-sending library or names a sending,
   forwarding or deleting call.
2. By trying: the IMAP and Graph connections refuse every such call before it leaves the machine.

testserver/ is excluded from (1): it is the fake mail *server* the demo runs against, not the assistant.
"""
import ast
import re
from pathlib import Path

import pytest

from inbox.mailbox import Mailbox
from inbox.mailbox.graph import check_request
from inbox.mailbox.imap import Refused, _Guard

ROOT = Path(__file__).resolve().parent.parent
ASSISTANT_CODE = [p for p in [*ROOT.glob("inbox/**/*.py"), *ROOT.glob("scripts/*.py"), ROOT / "start.py",
                              ROOT / "run_all.py", ROOT / "demo.py"] if p.exists()]

FORBIDDEN_IMPORTS = {"smtplib", "aiosmtplib", "yagmail", "exchangelib", "win32com", "O365", "redmail", "envelopes"}
FORBIDDEN_CALLS = re.compile(r"\b(?:sendmail|send_message|send_mail|sendMail|expunge|uid\(\s*['\"](?:COPY|MOVE)|"
                             r"\.delete\(|\.move\(|\.copy\(|/send\b|/forward\b|/replyAll\b|/reply['\"]|/move\b|/copy\b|"
                             r"\"DELETE\"|'DELETE')", re.I)


def test_found_the_code():
    assert len(ASSISTANT_CODE) >= 8


@pytest.mark.parametrize("path", ASSISTANT_CODE, ids=lambda p: p.relative_to(ROOT).as_posix())
def test_no_mail_sending_imports(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        names = []
        if isinstance(node, ast.Import):
            names = [a.name.split(".")[0] for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            names = [node.module.split(".")[0]]
        assert not set(names) & FORBIDDEN_IMPORTS, f"{path.name} imports {set(names) & FORBIDDEN_IMPORTS}"


@pytest.mark.parametrize("path", ASSISTANT_CODE, ids=lambda p: p.relative_to(ROOT).as_posix())
def test_no_send_delete_or_forward_calls(path):
    code = path.read_text(encoding="utf-8")
    # Docstrings and comments may *describe* what is forbidden; only code counts.
    tree = ast.parse(code)
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and \
                ast.get_docstring(node) and isinstance(node.body[0], ast.Expr):
            node.body[0].value = ast.Constant("")
    stripped = ast.unparse(tree)
    for m in FORBIDDEN_CALLS.finditer(stripped):
        line = stripped[max(0, m.start() - 60):m.end() + 40].replace("\n", " ")
        # The allow-list and deny-lists themselves name the things they refuse; those are not calls.
        if re.search(r"ALLOWED|FORBIDDEN|Refused|refuse|not allowed", line):
            continue
        pytest.fail(f"{path.name}: {m.group(0)!r} in ...{line}...")


def test_mailbox_interface_has_no_send_methods():
    public = {n for n in dir(Mailbox) if not n.startswith("_")}
    assert public == {"unprocessed", "fetch", "set_categories", "save_draft", "close", "name", "permissions"}


class FakeIMAP(_Guard):
    """Lets us call the guard without a server: anything that passes is recorded instead of sent."""
    def __init__(self):
        self.sent = []

    def _command(self, name, *args):
        return _Guard._command(self, name, *args)


@pytest.mark.parametrize("name,args", [
    ("UID", ("STORE", "5", "+FLAGS", "(\\Deleted)")),
    ("UID", ("STORE", "5", "FLAGS", "(AI-Quote)")),
    ("UID", ("STORE", "5", "-FLAGS", "(\\Seen)")),
    ("UID", ("COPY", "5", "Trash")),
    ("UID", ("MOVE", "5", "Trash")),
    ("UID", ("EXPUNGE", "5")),
    ("UID", ("FETCH", "5", "(BODY[])")),
    ("UID", ("FETCH", "5", "(RFC822)")),
    ("EXPUNGE", ()), ("CLOSE", ()), ("DELETE", ("INBOX",)), ("RENAME", ("INBOX", "x")), ("COPY", ("1", "Trash")),
    ("MOVE", ("1", "Trash")), ("STORE", ("1", "+FLAGS", "(\\Deleted)")), ("APPEND", ("INBOX", None, None)),
    ("APPEND", ("Sent", None, None)), ("APPEND", ("Outbox", None, None)), ("CREATE", ("x",)),
])
def test_imap_refuses(name, args):
    with pytest.raises(Refused):
        _Guard._command(FakeIMAP(), name, *args)


@pytest.mark.parametrize("method,path,body", [
    ("POST", "/messages/AAMk1/send", {}),
    ("POST", "/messages/AAMk1/reply", {"comment": "hi"}),
    ("POST", "/messages/AAMk1/replyAll", {"comment": "hi"}),
    ("POST", "/messages/AAMk1/forward", {"toRecipients": []}),
    ("POST", "/messages/AAMk1/createForward", {}),
    ("POST", "/messages/AAMk1/move", {"destinationId": "deleteditems"}),
    ("POST", "/messages/AAMk1/copy", {"destinationId": "x"}),
    ("DELETE", "/messages/AAMk1", None),
    ("POST", "/sendMail", {"message": {}}),
    ("PATCH", "/messages/AAMk1", {"isRead": True}),
    ("PATCH", "/messages/AAMk1", {"body": {"content": "x"}}),        # only our own drafts may get a body
    ("PATCH", "/messages/AAMk1", {"categories": ["x"], "parentFolderId": "junk"}),
    ("POST", "/messages", {"isDraft": False, "subject": "x"}),
    ("POST", "/mailFolders/inbox/messageRules", {}),
    ("GET", "/mailFolders/sentitems/messages", None),
])
def test_graph_refuses(method, path, body):
    with pytest.raises(Refused):
        check_request(method, path, body)


@pytest.mark.parametrize("method,path,body,own", [
    ("GET", "/mailFolders/inbox/messages", None, ()),
    ("GET", "/messages/AAMk1", None, ()),
    ("PATCH", "/messages/AAMk1", {"categories": ["AI: Quote"]}, ()),
    ("POST", "/messages/AAMk1/createReply", {}, ()),
    ("PATCH", "/messages/D1", {"body": {"contentType": "text", "content": "x"}}, ("D1",)),
    ("POST", "/messages", {"isDraft": True, "subject": "digest"}, ()),
])
def test_graph_allows_only_these(method, path, body, own):
    check_request(method, path, body, own)
