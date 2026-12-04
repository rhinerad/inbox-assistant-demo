"""Microsoft Graph connection (Outlook / Microsoft 365). STATUS: NOT YET VERIFIED on a real mailbox.

It is built and unit-tested against recorded Graph-shaped responses, but has not been run against a real
Microsoft 365 test mailbox yet. See docs/graph-setup.md for the steps (only the mailbox owner signs in).

Permissions requested: Mail.ReadWrite (read mail, save drafts, set categories) and, for a shared mailbox,
Mail.ReadWrite.Shared. Mail.Send is never requested, so the token itself cannot send mail.

Mail.ReadWrite would let a program delete or move mail through Graph, so every request goes through
_request, which allows only these calls and refuses everything else before it leaves the machine:
  GET   .../mailFolders/inbox/messages        list inbox mail
  GET   .../messages/{id}                     read one message (Graph never marks a message read on GET)
  PATCH .../messages/{id}                     with only {"categories": [...]} in the body
  POST  .../messages/{id}/createReply         makes a DRAFT reply (it does not send; /reply would)
  PATCH .../messages/{draft id}               with only {"body": ...} or {"subject": ...}, on a draft we made
  POST  .../messages                          a new draft in Drafts (used for the end-of-day digest)
No DELETE, no /send, /reply, /replyAll, /forward, /move or /copy.

Sign-in uses the device-code flow from the `msal` package: the program shows a short code, the mailbox owner
opens microsoft.com/devicelogin in their own browser and signs in there. The program never sees a password.
"""
import json
import os
import re
import urllib.parse
import urllib.request

from .base import Draft, Email, Mailbox
from .imap import Refused

GRAPH = "https://graph.microsoft.com/v1.0"
SCOPES = ["Mail.ReadWrite"]
SHARED_SCOPES = ["Mail.ReadWrite.Shared"]
PROCESSED = "AI-Processed"   # same label the assistant adds on every mailbox

_ID = r"[A-Za-z0-9_\-=%.]+"
ALLOWED = [
    ("GET", re.compile(r"^/mailFolders/inbox/messages$")),
    ("GET", re.compile(rf"^/messages/{_ID}$")),
    ("PATCH", re.compile(rf"^/messages/{_ID}$")),
    ("POST", re.compile(rf"^/messages/{_ID}/createReply$")),
    ("POST", re.compile(r"^/messages$")),
]
PATCH_KEYS = {"categories"}
DRAFT_PATCH_KEYS = {"body", "subject"}


def check_request(method, path, body, own_drafts=()):
    """Raise Refused unless (method, path, body) is one of the allowed calls. path is after /me or /users/x."""
    path = path.split("?", 1)[0]
    if not any(m == method and rx.match(path) for m, rx in ALLOWED):
        raise Refused(f"Graph {method} {path} is not allowed")
    if method == "PATCH":
        msg_id = path.rsplit("/", 1)[-1]
        keys = set((body or {}).keys())
        allowed = DRAFT_PATCH_KEYS if msg_id in own_drafts else PATCH_KEYS
        if not keys or not keys <= allowed:
            raise Refused(f"Graph PATCH may only change {sorted(allowed)}, not {sorted(keys - allowed)}")
    if method == "POST" and path == "/messages" and body and not body.get("isDraft", True):
        raise Refused("new messages must be drafts")


class GraphMailbox(Mailbox):
    name = "Microsoft 365 (Graph)"
    verified = False                  # set to True only after a run on a real test mailbox

    def __init__(self, client_id, tenant="organizations", mailbox=None, token_cache=None, transport=None):
        self.base = GRAPH + (f"/users/{urllib.parse.quote(mailbox)}" if mailbox else "/me")
        self.mailbox = mailbox
        self.own_drafts = set()
        self._transport = transport           # tests pass a fake; real use goes over HTTPS
        self._token = None
        if transport is None:
            self._token = _device_code_token(client_id, tenant, SHARED_SCOPES if mailbox else SCOPES, token_cache)

    # every call goes through here
    def _request(self, method, path, body=None, params=None):
        check_request(method, path, body, self.own_drafts)
        url = self.base + path + ("?" + urllib.parse.urlencode(params) if params else "")
        if self._transport:
            return self._transport(method, url, body)
        req = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": "Bearer " + self._token(),
                                              "Content-Type": "application/json",
                                              "Prefer": 'outlook.body-content-type="text"'})
        with urllib.request.urlopen(req, timeout=60) as r:
            data = r.read()
        return json.loads(data) if data else {}

    def unprocessed(self, limit=50):
        out = self._request("GET", "/mailFolders/inbox/messages",
                            params={"$select": "id,categories,receivedDateTime", "$orderby": "receivedDateTime asc",
                                    "$top": str(min(limit * 4, 200))})
        return [m["id"] for m in out.get("value", []) if PROCESSED not in m.get("categories", [])][:limit]

    def fetch(self, msg_id):
        m = self._request("GET", f"/messages/{msg_id}",
                          params={"$select": "id,subject,from,toRecipients,receivedDateTime,body,internetMessageId,"
                                             "categories,hasAttachments"})
        frm = (m.get("from") or {}).get("emailAddress", {})
        to = ", ".join(r["emailAddress"]["address"] for r in m.get("toRecipients", []))
        body = (m.get("body") or {}).get("content", "")
        if (m.get("body") or {}).get("contentType") == "html":
            body = re.sub(r"<[^>]+>", " ", body)
        return Email(id=m["id"], sender=f"{frm.get('name', '')} <{frm.get('address', '')}>", to=to,
                     subject=m.get("subject", ""), date=m.get("receivedDateTime", ""), body=body,
                     message_id=m.get("internetMessageId", ""),
                     attachments=["(has attachments)"] if m.get("hasAttachments") else [],
                     categories=m.get("categories", []))

    def set_categories(self, msg_id, categories):
        current = self._request("GET", f"/messages/{msg_id}", params={"$select": "categories"}).get("categories", [])
        self._request("PATCH", f"/messages/{msg_id}", {"categories": sorted(set(current) | set(categories))})

    def save_draft(self, draft: Draft):
        reply_to_id = draft.reply_to_id
        if reply_to_id:
            d = self._request("POST", f"/messages/{reply_to_id}/createReply", {})
            self.own_drafts.add(d["id"])
            self._request("PATCH", f"/messages/{d['id']}", {"body": {"contentType": "text", "content": draft.body}})
            return d["id"]
        d = self._request("POST", "/messages", {"subject": draft.subject, "isDraft": True,
                                                "body": {"contentType": "text", "content": draft.body},
                                                "toRecipients": [{"emailAddress": {"address": draft.to}}]})
        self.own_drafts.add(d["id"])
        return d["id"]


def _device_code_token(client_id, tenant, scopes, cache_path):
    """Sign in once with a device code; reuse the cached token after that. Returns a function giving a token."""
    import msal  # optional dependency: pip install msal

    cache = msal.SerializableTokenCache()
    cache_path = cache_path or os.path.join(os.path.dirname(__file__), "..", "..", ".assistant", "graph_token.json")
    if os.path.exists(cache_path):
        cache.deserialize(open(cache_path, encoding="utf-8").read())
    app = msal.PublicClientApplication(client_id, authority=f"https://login.microsoftonline.com/{tenant}",
                                       token_cache=cache)

    def token():
        accounts = app.get_accounts()
        res = app.acquire_token_silent(scopes, account=accounts[0]) if accounts else None
        if not res:
            flow = app.initiate_device_flow(scopes=scopes)
            print(flow["message"], flush=True)   # "To sign in, open https://microsoft.com/devicelogin and enter ..."
            res = app.acquire_token_by_device_flow(flow)
        if "access_token" not in res:
            raise RuntimeError(f"sign-in failed: {res.get('error_description', res)}")
        if cache.has_state_changed:
            os.makedirs(os.path.dirname(cache_path), exist_ok=True)
            open(cache_path, "w", encoding="utf-8").write(cache.serialize())
        return res["access_token"]

    token()
    return token
