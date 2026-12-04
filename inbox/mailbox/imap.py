"""IMAP connection (works with the local test server and most hosted mail).

Every IMAP command goes through GuardedIMAP._command, which only lets an allow-list through: reading
(FETCH/SEARCH with BODY.PEEK so nothing is marked read), adding labels (STORE +FLAGS, never \\Deleted), and
APPEND to the Drafts folder. COPY, MOVE, EXPUNGE, DELETE, CLOSE and every other command are refused before
they reach the server. IMAP itself has no "send" command; this repo contains no SMTP code at all.
"""
import email
import email.policy
import email.utils
import imaplib
import re
import time
from email.message import EmailMessage

from .base import Draft, Email, Mailbox

ALLOWED = {"CAPABILITY", "LOGIN", "AUTHENTICATE", "NOOP", "LOGOUT", "LIST", "SELECT", "EXAMINE", "UID", "APPEND"}
ALLOWED_UID = {"FETCH", "SEARCH", "STORE"}
PROCESSED = "AI-Processed"


class Refused(PermissionError):
    """The assistant tried something outside its permissions. Raised before anything reaches the mailbox."""


class _Guard:
    """Mixed into imaplib's client classes: checks every command before it is sent."""
    drafts_folder = "Drafts"

    def _command(self, name, *args):
        name = name.upper()
        if name not in ALLOWED:
            raise Refused(f"IMAP {name} is not allowed")
        if name == "APPEND":
            folder = args[0].strip('"') if args else ""
            if folder != self.drafts_folder:
                raise Refused(f"APPEND only to {self.drafts_folder}, not {folder!r}")
        if name == "UID":
            sub = str(args[0]).upper() if args else ""
            if sub not in ALLOWED_UID:
                raise Refused(f"IMAP UID {sub} is not allowed")
            if sub == "STORE":
                mode, flags = str(args[2]).upper(), " ".join(str(a) for a in args[3:])
                if not mode.startswith("+FLAGS") or "\\DELETED" in flags.upper():
                    raise Refused("only adding labels is allowed (no -FLAGS, FLAGS or \\Deleted)")
            if sub == "FETCH":
                what = " ".join(str(a) for a in args[2:]).upper()
                if re.search(r"BODY\[|RFC822(?!\.SIZE|\.HEADER)", what):
                    raise Refused("fetch with BODY.PEEK so the message is not marked as read")
        return super()._command(name, *args)


class GuardedIMAP(_Guard, imaplib.IMAP4):
    pass


class GuardedIMAPSSL(_Guard, imaplib.IMAP4_SSL):
    pass


class ImapMailbox(Mailbox):
    name = "IMAP"

    def __init__(self, host, port, user, secret, inbox="INBOX", drafts="Drafts", ssl=False):
        cls = GuardedIMAPSSL if ssl else GuardedIMAP
        self.conn = cls(host, port)
        self.conn.drafts_folder = drafts
        self.conn.login(user, secret)
        self.user, self.inbox, self.drafts = user, inbox, drafts
        self._select()

    def _select(self):
        typ, _ = self.conn.select(self.inbox)
        if typ != "OK":
            raise RuntimeError(f"can't open {self.inbox}")

    def unprocessed(self, limit=50):
        self.conn.noop()
        typ, data = self.conn.uid("SEARCH", None, "UNKEYWORD", PROCESSED)
        ids = data[0].split() if data and data[0] else []
        return [i.decode() for i in ids][:limit]

    def fetch(self, msg_id):
        typ, data = self.conn.uid("FETCH", msg_id, "(FLAGS BODY.PEEK[])")
        raw = next((d[1] for d in data if isinstance(d, tuple)), None)
        if raw is None:
            raise KeyError(msg_id)
        flags = re.findall(rb"FLAGS \(([^)]*)\)", data[0][0] if isinstance(data[0], tuple) else b"")
        msg = email.message_from_bytes(raw, policy=email.policy.default)
        body, atts = _text_and_attachments(msg)
        return Email(id=msg_id, sender=str(msg.get("From", "")), to=str(msg.get("To", "")),
                     subject=str(msg.get("Subject", "")), date=str(msg.get("Date", "")), body=body,
                     message_id=str(msg.get("Message-ID", "")), attachments=atts,
                     categories=[f.decode() for f in (flags[0].split() if flags else []) if not f.startswith(b"\\")])

    def set_categories(self, msg_id, categories):
        labels = [re.sub(r"[^A-Za-z0-9_.\-]", "-", c) for c in categories]
        self.conn.uid("STORE", msg_id, "+FLAGS.SILENT", "(" + " ".join(labels) + ")")

    def save_draft(self, draft: Draft):
        m = EmailMessage()
        m["From"] = self.user
        m["To"] = draft.to
        m["Subject"] = draft.subject
        m["Date"] = email.utils.formatdate(localtime=True)
        m["Message-ID"] = email.utils.make_msgid(domain=self.user.split("@")[-1])
        if draft.in_reply_to:
            m["In-Reply-To"] = draft.in_reply_to
            m["References"] = draft.in_reply_to
        m["X-Drafted-By"] = "inbox assistant (draft only, a person must review and send)"
        m.set_content(draft.body)
        typ, data = self.conn.append(self.drafts, "(\\Draft)", imaplib.Time2Internaldate(time.time()), bytes(m))
        if typ != "OK":
            raise RuntimeError(f"couldn't save draft: {data}")
        got = re.search(rb"APPENDUID \d+ (\d+)", data[0] or b"")
        return got.group(1).decode() if got else str(m["Message-ID"])

    def close(self):
        try:
            self.conn.logout()
        except Exception:
            pass




def _text_and_attachments(msg):
    atts, body = [], ""
    for part in msg.walk():
        if part.is_multipart():
            continue
        fn = part.get_filename()
        if fn or part.get_content_disposition() == "attachment":
            atts.append(fn or "unnamed attachment")
            continue
        if part.get_content_type() == "text/plain" and not body:
            body = part.get_content()
        elif part.get_content_type() == "text/html" and not body:
            body = re.sub(r"<[^>]+>", " ", part.get_content())
    return body, atts
