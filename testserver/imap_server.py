"""A small IMAP4rev1 test mail server, for developing and demonstrating the assistant without any real account.

It is NOT part of the assistant. It stands in for the agency's mail server: it holds an INBOX, Drafts, Sent and
Trash folder, speaks enough IMAP for the assistant and for an ordinary mail client (Thunderbird) to connect, and
delivers new mail by watching a spool folder (testserver/deliver.py drops .eml files there). It never sends
mail anywhere: there is no SMTP in this repo at all.

Listens on 127.0.0.1 only. The login is created on first start and written to <store>/test-login.json.

  python -m testserver.imap_server [--store .mailstore] [--port 1143]
"""
import argparse
import asyncio
import email
import email.policy
import email.utils
import json
import os
import re
import secrets
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FOLDERS = {"INBOX": "", "Drafts": "\\Drafts", "Sent": "\\Sent", "Trash": "\\Trash", "Junk": "\\Junk"}
SYSTEM_FLAGS = ["\\Answered", "\\Flagged", "\\Deleted", "\\Seen", "\\Draft"]
CAPS = "IMAP4rev1 IDLE UIDPLUS SPECIAL-USE LITERAL+ ID NAMESPACE UNSELECT MOVE ENABLE AUTH=PLAIN"


# ----------------------------------------------------------------------------------------------- storage

class Message:
    __slots__ = ("uid", "flags", "internaldate", "raw", "_parsed")

    def __init__(self, uid, raw, flags=(), internaldate=None):
        self.uid, self.raw = uid, raw
        self.flags = set(flags)
        self.internaldate = internaldate or time.time()
        self._parsed = None

    @property
    def parsed(self):
        if self._parsed is None:
            self._parsed = email.message_from_bytes(self.raw, policy=email.policy.compat32)
        return self._parsed


class Folder:
    def __init__(self, name, path):
        self.name, self.path = name, path
        self.uidvalidity = int(time.time())
        self.uidnext = 1
        self.messages = []
        self.keywords = set()

    def load(self):
        meta = self.path / "meta.json"
        if not meta.exists():
            return
        m = json.loads(meta.read_text(encoding="utf-8"))
        self.uidvalidity, self.uidnext = m["uidvalidity"], m["uidnext"]
        self.keywords = set(m.get("keywords", []))
        for rec in m["messages"]:
            raw = (self.path / f"{rec['uid']}.eml").read_bytes()
            self.messages.append(Message(rec["uid"], raw, rec["flags"], rec["internaldate"]))

    def save(self):
        self.path.mkdir(parents=True, exist_ok=True)
        meta = {"uidvalidity": self.uidvalidity, "uidnext": self.uidnext, "keywords": sorted(self.keywords),
                "messages": [{"uid": m.uid, "flags": sorted(m.flags - {"\\Recent"}),
                              "internaldate": m.internaldate} for m in self.messages]}
        (self.path / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")

    def add(self, raw, flags=(), internaldate=None):
        raw = _crlf(raw)
        msg = Message(self.uidnext, raw, flags, internaldate)
        self.uidnext += 1
        self.path.mkdir(parents=True, exist_ok=True)
        (self.path / f"{msg.uid}.eml").write_bytes(raw)
        self.messages.append(msg)
        self.keywords |= {f for f in msg.flags if not f.startswith("\\")}
        self.save()
        return msg

    def expunge(self):
        gone = [m for m in self.messages if "\\Deleted" in m.flags]
        self.messages = [m for m in self.messages if "\\Deleted" not in m.flags]
        for m in gone:
            (self.path / f"{m.uid}.eml").unlink(missing_ok=True)
        self.save()
        return gone


class Store:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.folders = {}
        for name in FOLDERS:
            self._open(name)
        for d in sorted(self.root.glob("folders/*")):
            if d.is_dir() and d.name not in self.folders:
                self._open(d.name)
        self.spool = self.root / "spool"
        self.spool.mkdir(exist_ok=True)
        self.version = 0          # bumped on every change, so idle sessions know to look
        login = self.root / "test-login.json"
        if not login.exists():
            login.write_text(json.dumps({"user": os.environ.get("MAILBOX_ADDRESS", "service@marlowfinch.example.com"), "secret": secrets.token_urlsafe(12),
                                         "host": "127.0.0.1", "imap_port": 1143,
                                         "note": "Local test server login, made on first start. Not a real account."},
                                        indent=1), encoding="utf-8")
        self.login = json.loads(login.read_text(encoding="utf-8"))

    def _open(self, name):
        f = Folder(name, self.root / "folders" / name)
        f.load()
        self.folders[name] = f
        return f

    def get(self, name):
        if name.upper() == "INBOX":
            name = "INBOX"
        return self.folders.get(name)

    def create(self, name):
        f = self._open(name)
        f.save()
        return f

    def deliver_spool(self):
        n = 0
        for p in sorted(self.spool.glob("*.eml")):
            try:
                raw = p.read_bytes()
            except OSError:
                continue
            self.folders["INBOX"].add(raw, flags={"\\Recent"})
            p.unlink()
            n += 1
        if n:
            self.version += 1
        return n


def _crlf(raw):
    return re.sub(rb"\r?\n", b"\r\n", raw)


# ----------------------------------------------------------------------------------------------- parsing

LIT = "\x00{}\x00"


class Literal(bytes):
    pass


def tokenize(s, lits):
    """Turn the rest of a command line into atoms, quoted strings, literals and nested lists."""
    pos, stack, out = 0, [], []
    cur = out
    n = len(s)
    while pos < n:
        c = s[pos]
        if c == " ":
            pos += 1
        elif c == "(":
            stack.append(cur)
            new = []
            cur.append(new)
            cur = new
            pos += 1
        elif c == ")":
            cur = stack.pop() if stack else out
            pos += 1
        elif c == '"':
            pos += 1
            buf = []
            while pos < n and s[pos] != '"':
                if s[pos] == "\\" and pos + 1 < n:
                    pos += 1
                buf.append(s[pos])
                pos += 1
            pos += 1
            cur.append("".join(buf))
        elif c == "\x00":
            end = s.index("\x00", pos + 1)
            cur.append(Literal(lits[int(s[pos + 1:end])]))
            pos = end + 1
        else:
            start, depth = pos, 0
            while pos < n:
                ch = s[pos]
                if ch == "[":
                    depth += 1
                elif ch == "]":
                    depth -= 1
                elif depth == 0 and ch in " ()":
                    break
                pos += 1
            cur.append(s[start:pos])
    return out


def seqset(spec, values, star):
    """Which of `values` (sorted ints) are in an IMAP sequence set like 1:3,7,9:*."""
    want = []
    for part in spec.split(","):
        a, _, b = part.partition(":")
        lo = star if a == "*" else int(a)
        hi = lo if not b else (star if b == "*" else int(b))
        lo, hi = min(lo, hi), max(lo, hi)
        want.append((lo, hi))
    return [v for v in values if any(lo <= v <= hi for lo, hi in want)]


def q(s):
    """Quote a value for a response: NIL, a quoted string, or a literal when it has odd characters."""
    if s is None:
        return "NIL"
    if isinstance(s, bytes):
        s = s.decode("utf-8", "replace")
    if any(ch in s for ch in '\r\n"\\') or any(ord(ch) > 126 for ch in s):
        b = s.encode("utf-8")
        return "{%d}\r\n" % len(b) + s
    return '"' + s + '"'


def addr_list(value):
    if not value:
        return "NIL"
    items = []
    for name, addr in email.utils.getaddresses([value]):
        mbox, _, host = addr.partition("@")
        items.append("(" + " ".join([q(name or None), "NIL", q(mbox or None), q(host or None)]) + ")")
    return "(" + "".join(items) + ")" if items else "NIL"


def envelope(m):
    h = m.parsed
    frm = h.get("From")
    return "(" + " ".join([
        q(h.get("Date")), q(h.get("Subject")), addr_list(frm), addr_list(h.get("Sender") or frm),
        addr_list(h.get("Reply-To") or frm), addr_list(h.get("To")), addr_list(h.get("Cc")),
        addr_list(h.get("Bcc")), q(h.get("In-Reply-To")), q(h.get("Message-ID"))]) + ")"


def _split(raw):
    i = raw.find(b"\r\n\r\n")
    return (raw, b"") if i < 0 else (raw[:i + 4], raw[i + 4:])


def _part_bytes(part):
    return _crlf(part.as_bytes())


def bodystructure(part, extended=True):
    if part.is_multipart():
        subs = "".join(bodystructure(p, extended) for p in part.get_payload())
        sub = q(part.get_content_subtype())
        if extended:
            b = part.get_boundary()
            return "(" + subs + " " + sub + (f' ("boundary" {q(b)})' if b else " NIL") + " NIL NIL)"
        return "(" + subs + " " + sub + ")"
    ctype, csub = part.get_content_maintype(), part.get_content_subtype()
    params = [f"{q(k)} {q(v)}" for k, v in part.get_params()[1:]] if part.get_params() else []
    if ctype == "text" and not any(p.lower().startswith('"charset"') for p in params):
        params.append('"charset" "us-ascii"')
    body = _split(_part_bytes(part))[1]
    enc = part.get("Content-Transfer-Encoding", "7bit")
    fields = [q(ctype), q(csub), "(" + " ".join(params) + ")" if params else "NIL", q(part.get("Content-ID")),
              q(part.get("Content-Description")), q(enc), str(len(body))]
    if ctype == "text":
        fields.append(str(body.count(b"\r\n") + (0 if body.endswith(b"\r\n") or not body else 1)))
    if extended:
        disp = part.get("Content-Disposition")
        if disp:
            kind, _, rest = disp.partition(";")
            fn = part.get_filename()
            fields += ["NIL", "(" + q(kind.strip()) + (f' ("filename" {q(fn)})' if fn else " NIL") + ")", "NIL"]
    return "(" + " ".join(fields) + ")"


def section_bytes(m, section):
    """BODY[section] contents."""
    raw = m.raw
    sec = section.upper()
    if sec == "":
        return raw
    if sec == "HEADER":
        return _split(raw)[0]
    if sec == "TEXT":
        return _split(raw)[1]
    mt = re.match(r"HEADER\.FIELDS(\.NOT)?\s*\((.*)\)", section, re.I)
    if mt:
        names = {x.lower() for x in mt.group(2).replace('"', "").split()}
        head = _split(raw)[0].decode("utf-8", "replace")
        blocks = re.split(r"\r\n(?![ \t])", head.strip("\r\n"))
        keep = [b for b in blocks if (b.split(":", 1)[0].strip().lower() in names) != bool(mt.group(1))]
        return ("\r\n".join(keep) + "\r\n\r\n").encode("utf-8")
    # numeric part, optionally .MIME / .HEADER / .TEXT
    nums = re.match(r"([\d.]+?)(?:\.(MIME|HEADER|TEXT))?$", section, re.I)
    if not nums:
        return b""
    part = m.parsed
    for n in nums.group(1).split("."):
        n = int(n)
        if part.is_multipart():
            subs = part.get_payload()
            if n > len(subs):
                return b""
            part = subs[n - 1]
        elif n != 1:
            return b""
    pb = _part_bytes(part)
    tail = (nums.group(2) or "").upper()
    if tail in ("MIME", "HEADER"):
        return _split(pb)[0]
    if part is m.parsed and not m.parsed.is_multipart():
        return _split(raw)[1]
    return _split(pb)[1]


def imap_date(ts):
    return time.strftime("%d-%b-%Y %H:%M:%S +0000", time.gmtime(ts))


def parse_imap_date(s):
    for fmt in ("%d-%b-%Y %H:%M:%S %z", "%d-%b-%Y"):
        try:
            import datetime
            return datetime.datetime.strptime(s.strip(), fmt).timestamp()
        except ValueError:
            continue
    return time.time()


# ----------------------------------------------------------------------------------------------- session

class Session:
    def __init__(self, server, reader, writer, preauth=False):
        self.server, self.store = server, server.store
        self.preauth = preauth
        self.reader, self.writer = reader, writer
        self.authed = False
        self.folder = None
        self.readonly = False
        self.known = []            # uids this session has been told about, in order
        self.known_flags = {}
        self.seen_version = -1

    # -- io
    def send(self, line):
        self.writer.write((line + "\r\n").encode("utf-8"))

    async def read_command(self):
        line = await self.reader.readline()
        if not line:
            return None
        lits, text = [], ""
        while True:
            s = line.decode("utf-8", "replace").rstrip("\r\n")
            m = re.search(r"\{(\d+)(\+?)\}$", s)
            if not m:
                text += s
                return text, lits
            text += s[:m.start()] + LIT.format(len(lits))
            if not m.group(2):
                self.send("+ Ready for literal data")
                await self.writer.drain()
            lits.append(await self.reader.readexactly(int(m.group(1))))
            line = await self.reader.readline()

    async def run(self):
        if self.preauth:
            self.authed = True
            self.send(f"* PREAUTH [CAPABILITY {CAPS}] Marlow & Finch TEST mail server, demo mail-client port")
        else:
            self.send(f"* OK [CAPABILITY {CAPS}] Marlow & Finch TEST mail server ready (local only, not a real account)")
        peer = self.writer.get_extra_info("peername")
        print(f"{time.strftime('%H:%M:%S')} client connected{' (demo client port)' if self.preauth else ''} from {peer[0]}",
              flush=True)
        await self.writer.drain()
        try:
            while True:
                got = await self.read_command()
                if got is None:
                    break
                text, lits = got
                if not text.strip():
                    continue
                tag, _, rest = text.partition(" ")
                cmd, _, args = rest.partition(" ")
                cmd = cmd.upper()
                try:
                    done = await self.dispatch(tag, cmd, args, lits)
                except Exception as e:  # a bad command must not kill the server
                    self.send(f"{tag} BAD {type(e).__name__}: {e}")
                    done = False
                await self.writer.drain()
                if done:
                    break
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            try:
                self.writer.close()
            except Exception:
                pass

    # -- state sync: tell this session about new, changed and removed messages
    def sync(self, report=True):
        f = self.store.get(self.folder) if self.folder else None
        if f is None:
            return
        cur = [m.uid for m in f.messages]
        curset = set(cur)
        if report:
            gone = [u for u in self.known if u not in curset]
            for u in gone:
                self.send(f"* {self.known.index(u) + 1} EXPUNGE")
                self.known.remove(u)
            for m in f.messages:
                if m.uid in self.known_flags and self.known_flags[m.uid] != m.flags:
                    seq = self.known.index(m.uid) + 1
                    self.send(f"* {seq} FETCH (UID {m.uid} FLAGS ({' '.join(sorted(m.flags))}))")
            new = [u for u in cur if u not in set(self.known)]
            if new:
                self.known += new
                self.send(f"* {len(self.known)} EXISTS")
                self.send(f"* {sum(1 for m in f.messages if chr(92) + 'Recent' in m.flags)} RECENT")
        else:
            self.known = cur
        self.known_flags = {m.uid: set(m.flags) for m in f.messages}
        self.seen_version = self.store.version

    def msgs_for(self, spec, uid):
        f = self.store.get(self.folder)
        by_uid = {m.uid: m for m in f.messages}
        known = [u for u in self.known if u in by_uid]
        if uid:
            star = known[-1] if known else 0
            return [(known.index(u) + 1, by_uid[u]) for u in seqset(spec, known, star)]
        seqs = seqset(spec, list(range(1, len(known) + 1)), len(known))
        return [(s, by_uid[known[s - 1]]) for s in seqs]

    # -- commands
    async def dispatch(self, tag, cmd, args, lits):
        toks = tokenize(args, lits)
        if cmd == "CAPABILITY":
            self.send(f"* CAPABILITY {CAPS}")
        elif cmd == "NOOP" or cmd == "CHECK":
            self.sync()
        elif cmd == "LOGOUT":
            self.send("* BYE logging out")
            self.send(f"{tag} OK LOGOUT completed")
            return True
        elif cmd == "ID":
            self.send('* ID ("name" "marlow-finch-test-server")')
        elif cmd == "ENABLE":
            self.send("* ENABLED")
        elif cmd == "LOGIN":
            user, secret = (str(t) if not isinstance(t, Literal) else t.decode() for t in toks[:2])
            if user.lower() != self.store.login["user"].lower() or secret != self.store.login["secret"]:
                self.send(f"{tag} NO [AUTHENTICATIONFAILED] wrong login")
                return False
            self.authed = True
        elif cmd == "AUTHENTICATE":
            if str(toks[0]).upper() != "PLAIN":
                self.send(f"{tag} NO unsupported mechanism")
                return False
            if len(toks) > 1:
                blob = str(toks[1])
            else:
                self.send("+ ")
                await self.writer.drain()
                blob = (await self.reader.readline()).decode().strip()
            import base64
            parts = base64.b64decode(blob).split(b"\x00")
            if len(parts) != 3 or parts[1].decode().lower() != self.store.login["user"].lower() \
                    or parts[2].decode() != self.store.login["secret"]:
                self.send(f"{tag} NO [AUTHENTICATIONFAILED] wrong login")
                return False
            self.authed = True
        elif not self.authed:
            self.send(f"{tag} NO log in first")
            return False
        elif cmd == "NAMESPACE":
            self.send('* NAMESPACE (("" "/")) NIL NIL')
        elif cmd in ("LIST", "LSUB", "XLIST"):
            self.do_list(toks, cmd)
        elif cmd == "STATUS":
            self.do_status(toks)
        elif cmd in ("SELECT", "EXAMINE"):
            name = str(toks[0])
            f = self.store.get(name)
            if f is None:
                self.send(f"{tag} NO [NONEXISTENT] no such folder")
                return False
            self.folder, self.readonly = f.name, cmd == "EXAMINE"
            self.sync(report=False)
            flags = " ".join(SYSTEM_FLAGS + sorted(f.keywords))
            self.send(f"* FLAGS ({flags})")
            self.send(f"* OK [PERMANENTFLAGS ({flags} \\*)] flags and keywords allowed")
            self.send(f"* {len(f.messages)} EXISTS")
            self.send(f"* {sum(1 for m in f.messages if chr(92) + 'Recent' in m.flags)} RECENT")
            self.send(f"* OK [UIDVALIDITY {f.uidvalidity}] uids valid")
            self.send(f"* OK [UIDNEXT {f.uidnext}] next uid")
            if not self.readonly:
                for m in f.messages:
                    m.flags.discard("\\Recent")
            self.send(f"{tag} OK [{'READ-ONLY' if self.readonly else 'READ-WRITE'}] {cmd} completed")
            return False
        elif cmd in ("CLOSE", "UNSELECT"):
            if cmd == "CLOSE" and self.folder and not self.readonly:
                self.store.get(self.folder).expunge()
                self.store.version += 1
            self.folder = None
        elif cmd == "CREATE":
            self.store.create(str(toks[0]))
        elif cmd in ("SUBSCRIBE", "UNSUBSCRIBE"):
            pass
        elif cmd in ("DELETE", "RENAME"):
            self.send(f"{tag} NO folders can't be deleted or renamed on this test server")
            return False
        elif cmd == "APPEND":
            self.do_append(tag, toks)
            return False
        elif cmd == "IDLE":
            await self.do_idle(tag)
            return False
        elif self.folder is None:
            self.send(f"{tag} NO select a folder first")
            return False
        elif cmd == "UID":
            sub = str(toks[0]).upper()
            return self.selected(tag, sub, toks[1:], uid=True, label="UID " + sub)
        else:
            return self.selected(tag, cmd, toks, uid=False, label=cmd)
        self.send(f"{tag} OK {cmd} completed")
        return False

    def selected(self, tag, cmd, toks, uid, label):
        if cmd == "FETCH":
            self.do_fetch(toks, uid)
        elif cmd == "SEARCH":
            self.do_search(toks, uid)
        elif cmd == "STORE":
            if self.readonly:
                self.send(f"{tag} NO read-only")
                return False
            self.do_store(toks, uid)
        elif cmd in ("COPY", "MOVE"):
            dest = self.store.get(str(toks[1]))
            if dest is None:
                self.send(f"{tag} NO [TRYCREATE] no such folder")
                return False
            pairs = self.msgs_for(str(toks[0]), uid)
            new = [dest.add(m.raw, m.flags - {"\\Recent"}, m.internaldate).uid for _, m in pairs]
            if pairs:
                self.send(f"* OK [COPYUID {dest.uidvalidity} {','.join(str(m.uid) for _, m in pairs)} "
                          f"{','.join(map(str, new))}]")
            if cmd == "MOVE":
                for _, m in pairs:
                    m.flags.add("\\Deleted")
                self.store.get(self.folder).expunge()
            self.store.version += 1
            self.sync()
        elif cmd == "EXPUNGE":
            self.store.get(self.folder).expunge()
            self.store.version += 1
            self.sync()
        else:
            self.send(f"{tag} BAD unknown command {label}")
            return False
        self.send(f"{tag} OK {label} completed")
        return False

    def do_list(self, toks, cmd):
        ref, pat = str(toks[0]) if toks else "", str(toks[1]) if len(toks) > 1 else "*"
        if isinstance(ref, list):
            ref = ""
        pat = (ref + pat) if ref else pat
        if pat == "":
            self.send(f'* {cmd} (\\Noselect) "/" ""')
            return
        rx = re.compile("^" + re.escape(pat).replace(r"\*", ".*").replace("%", "[^/]*") + "$", re.I)
        for name in self.store.folders:
            if rx.match(name):
                attrs = ["\\HasNoChildren"] + ([FOLDERS[name]] if FOLDERS.get(name) else [])
                self.send(f'* {cmd} ({" ".join(attrs)}) "/" {q(name)}')

    def do_status(self, toks):
        f = self.store.get(str(toks[0]))
        if f is None:
            return
        items = [str(x).upper() for x in toks[1]]
        vals = {"MESSAGES": len(f.messages), "RECENT": sum("\\Recent" in m.flags for m in f.messages),
                "UIDNEXT": f.uidnext, "UIDVALIDITY": f.uidvalidity,
                "UNSEEN": sum("\\Seen" not in m.flags for m in f.messages)}
        self.send(f"* STATUS {q(f.name)} (" + " ".join(f"{k} {vals.get(k, 0)}" for k in items) + ")")

    def do_append(self, tag, toks):
        name = str(toks[0])
        f = self.store.get(name)
        if f is None:
            self.send(f"{tag} NO [TRYCREATE] no such folder")
            return
        flags, date, data = set(), None, None
        for t in toks[1:]:
            if isinstance(t, list):
                flags = {str(x) for x in t}
            elif isinstance(t, Literal):
                data = bytes(t)
            else:
                date = parse_imap_date(str(t))
        msg = f.add(data or b"", flags, date)
        self.store.version += 1
        self.send(f"{tag} OK [APPENDUID {f.uidvalidity} {msg.uid}] APPEND completed")

    async def do_idle(self, tag):
        self.send("+ idling")
        await self.writer.drain()
        line_task = asyncio.ensure_future(self.reader.readline())
        while True:
            if self.store.version != self.seen_version:
                self.sync()
                await self.writer.drain()
            done, _ = await asyncio.wait({line_task}, timeout=0.5)
            if done:
                break
        self.send(f"{tag} OK IDLE terminated")

    def do_search(self, toks, uid):
        f = self.store.get(self.folder)
        seq_of = {u: i + 1 for i, u in enumerate(self.known)}
        msgs = [m for m in f.messages if m.uid in seq_of]
        if toks and str(toks[0]).upper() == "CHARSET":
            toks = toks[2:]

        def match(m, ts):
            i = 0
            ok = True
            while i < len(ts):
                t = ts[i]
                if isinstance(t, list):
                    ok &= match(m, t)
                    i += 1
                    continue
                k = str(t).upper()
                i += 1
                if k == "ALL":
                    pass
                elif k == "NOT":
                    ok &= not match(m, [ts[i]] + ([ts[i + 1]] if _takes_arg(ts[i]) else []))
                    i += 2 if _takes_arg(ts[i]) else 1
                elif k == "OR":
                    a = [ts[i]] + ([ts[i + 1]] if _takes_arg(ts[i]) else [])
                    i += len(a)
                    b = [ts[i]] + ([ts[i + 1]] if _takes_arg(ts[i]) else [])
                    i += len(b)
                    ok &= match(m, a) or match(m, b)
                elif k in ("SEEN", "ANSWERED", "FLAGGED", "DELETED", "DRAFT", "RECENT"):
                    ok &= ("\\" + k.capitalize()) in m.flags
                elif k in ("UNSEEN", "UNANSWERED", "UNFLAGGED", "UNDELETED", "UNDRAFT"):
                    ok &= ("\\" + k[2:].capitalize()) not in m.flags
                elif k == "NEW":
                    ok &= "\\Recent" in m.flags and "\\Seen" not in m.flags
                elif k == "KEYWORD":
                    ok &= str(ts[i]) in m.flags
                    i += 1
                elif k == "UNKEYWORD":
                    ok &= str(ts[i]) not in m.flags
                    i += 1
                elif k == "UID":
                    ok &= m.uid in seqset(str(ts[i]), [m.uid], f.uidnext)
                    i += 1
                elif k in ("SINCE", "BEFORE", "ON", "SENTSINCE", "SENTBEFORE", "SENTON"):
                    d = parse_imap_date(str(ts[i]))
                    i += 1
                    day = m.internaldate - (m.internaldate % 86400)
                    ok &= day >= d if "SINCE" in k else (day < d if "BEFORE" in k else day == d)
                elif k in ("FROM", "TO", "SUBJECT", "CC", "BODY", "TEXT"):
                    needle = str(ts[i]).lower()
                    i += 1
                    hay = (m.raw.decode("utf-8", "replace") if k in ("BODY", "TEXT")
                           else str(m.parsed.get(k.capitalize(), "")))
                    ok &= needle in hay.lower()
                elif k == "HEADER":
                    ok &= str(ts[i + 1]).lower() in str(m.parsed.get(str(ts[i]), "")).lower()
                    i += 2
                elif k in ("LARGER", "SMALLER"):
                    n = int(str(ts[i]))
                    i += 1
                    ok &= len(m.raw) > n if k == "LARGER" else len(m.raw) < n
                elif re.match(r"^[\d*:,]+$", k):
                    ok &= seq_of[m.uid] in seqset(k, [seq_of[m.uid]], len(self.known))
                else:
                    pass  # unknown key: don't filter on it
            return ok

        hits = [m for m in msgs if match(m, toks)]
        self.send("* SEARCH" + "".join(f" {m.uid if uid else seq_of[m.uid]}" for m in hits))

    def do_store(self, toks, uid):
        mode = str(toks[1]).upper()
        flags = toks[2] if isinstance(toks[2], list) else toks[2:]
        flags = {str(x) for x in flags}
        f = self.store.get(self.folder)
        for seq, m in self.msgs_for(str(toks[0]), uid):
            if mode.startswith("+"):
                m.flags |= flags
            elif mode.startswith("-"):
                m.flags -= flags
            else:
                m.flags = flags | (m.flags & {"\\Recent"})
            f.keywords |= {x for x in flags if not x.startswith("\\")}
            if ".SILENT" not in mode:
                self.send(f"* {seq} FETCH ({'UID %d ' % m.uid if uid else ''}FLAGS ({' '.join(sorted(m.flags))}))")
        self.known_flags.update({m.uid: set(m.flags) for m in f.messages})
        f.save()
        self.store.version += 1

    def do_fetch(self, toks, uid):
        spec, items = str(toks[0]), toks[1] if isinstance(toks[1], list) else toks[1:]
        items = [str(i) for i in items]
        macro = {"ALL": ["FLAGS", "INTERNALDATE", "RFC822.SIZE", "ENVELOPE"],
                 "FAST": ["FLAGS", "INTERNALDATE", "RFC822.SIZE"],
                 "FULL": ["FLAGS", "INTERNALDATE", "RFC822.SIZE", "ENVELOPE", "BODY"]}
        if len(items) == 1 and items[0].upper() in macro:
            items = macro[items[0].upper()]
        if uid and "UID" not in [i.upper() for i in items]:
            items = ["UID"] + items
        f = self.store.get(self.folder)
        changed = False
        for seq, m in self.msgs_for(spec, uid):
            parts = []
            for it in items:
                up = it.upper()
                if up == "UID":
                    parts.append(f"UID {m.uid}")
                elif up == "FLAGS":
                    parts.append(f"FLAGS ({' '.join(sorted(m.flags))})")
                elif up == "INTERNALDATE":
                    parts.append(f'INTERNALDATE "{imap_date(m.internaldate)}"')
                elif up in ("RFC822.SIZE",):
                    parts.append(f"RFC822.SIZE {len(m.raw)}")
                elif up == "ENVELOPE":
                    parts.append("ENVELOPE " + envelope(m))
                elif up == "BODYSTRUCTURE":
                    parts.append("BODYSTRUCTURE " + bodystructure(m.parsed))
                elif up == "BODY":
                    parts.append("BODY " + bodystructure(m.parsed, extended=False))
                elif up in ("RFC822", "RFC822.HEADER", "RFC822.TEXT"):
                    sec = {"RFC822": "", "RFC822.HEADER": "HEADER", "RFC822.TEXT": "TEXT"}[up]
                    data = section_bytes(m, sec)
                    parts.append(f"{up} {{{len(data)}}}\r\n".encode() + data)
                    if up != "RFC822.HEADER" and "\\Seen" not in m.flags and not self.readonly:
                        m.flags.add("\\Seen")
                        changed = True
                elif up.startswith("BODY[") or up.startswith("BODY.PEEK["):
                    mt = re.match(r"BODY(\.PEEK)?\[(.*)\](?:<(\d+)(?:\.(\d+))?>)?$", it, re.I | re.S)
                    peek, sec, start, length = mt.group(1), mt.group(2), mt.group(3), mt.group(4)
                    data = section_bytes(m, sec)
                    name = f"BODY[{sec}]"
                    if start is not None:
                        s = int(start)
                        data = data[s:s + int(length)] if length else data[s:]
                        name += f"<{s}>"
                    parts.append(f"{name} {{{len(data)}}}\r\n".encode() + data)
                    if not peek and "\\Seen" not in m.flags and not self.readonly:
                        m.flags.add("\\Seen")
                        changed = True
            if changed and "FLAGS" not in [i.upper() for i in items]:
                parts.append(f"FLAGS ({' '.join(sorted(m.flags))})")
            blob = b" ".join(p if isinstance(p, bytes) else p.encode("utf-8") for p in parts)
            self.writer.write(f"* {seq} FETCH (".encode() + blob + b")\r\n")
        if changed:
            f.save()
            self.known_flags.update({m.uid: set(m.flags) for m in f.messages})
            self.store.version += 1


def _takes_arg(t):
    return str(t).upper() in {"KEYWORD", "UNKEYWORD", "UID", "SINCE", "BEFORE", "ON", "FROM", "TO", "SUBJECT",
                              "CC", "BODY", "TEXT", "LARGER", "SMALLER", "SENTSINCE", "SENTBEFORE", "SENTON"}


# ----------------------------------------------------------------------------------------------- server

class Server:
    def __init__(self, store_dir, host="127.0.0.1", port=1143, client_port=None):
        """client_port: optional second port for a mail client in a local demo. It greets as already logged in
        (IMAP PREAUTH), so nobody has to type the test login into Thunderbird. Only ever on 127.0.0.1."""
        self.store = Store(store_dir)
        self.host, self.port, self.client_port = host, port, client_port

    async def _client(self, reader, writer):
        await Session(self, reader, writer).run()

    async def _demo_client(self, reader, writer):
        await Session(self, reader, writer, preauth=True).run()

    async def _spool_loop(self):
        while True:
            self.store.deliver_spool()
            await asyncio.sleep(0.3)

    async def serve(self, ready=None):
        srv = await asyncio.start_server(self._client, self.host, self.port)
        if self.client_port:
            await asyncio.start_server(self._demo_client, "127.0.0.1", self.client_port)
        spool = asyncio.ensure_future(self._spool_loop())
        if ready:
            ready()
        try:
            async with srv:
                await srv.serve_forever()
        finally:
            spool.cancel()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--store", default=str(ROOT / ".mailstore"))
    ap.add_argument("--port", type=int, default=1143)
    ap.add_argument("--client-port", type=int, help="also open a pre-logged-in port for a local mail client (demo)")
    a = ap.parse_args()
    s = Server(a.store, port=a.port, client_port=a.client_port)
    print(f"Test mail server on 127.0.0.1:{a.port}  (login in {Path(a.store) / 'test-login.json'})", flush=True)
    try:
        asyncio.run(s.serve())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
