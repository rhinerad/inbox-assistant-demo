"""A small local status page: what the assistant did, urgent alerts, and the kill switch button.

  python -m inbox.dashboard            then open http://127.0.0.1:8025

Read-only except for the kill switch. Listens on 127.0.0.1 only.
"""
import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import audit, office, task

PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>Inbox assistant: status</title>
<style>
body{font-family:Segoe UI,Helvetica,Arial,sans-serif;margin:0;background:#f6f7f9;color:#1d2330}
header{background:#1d3557;color:#fff;padding:14px 22px;display:flex;align-items:center;gap:18px}
header h1{font-size:18px;margin:0;font-weight:600} header .sub{opacity:.8;font-size:13px}
#kill{margin-left:auto;border:0;border-radius:6px;padding:9px 16px;font-weight:600;cursor:pointer}
.on{background:#e63946;color:#fff} .off{background:#fff;color:#1d3557}
main{display:grid;grid-template-columns:2fr 1fr;gap:18px;padding:18px 22px}
section{background:#fff;border-radius:8px;box-shadow:0 1px 3px #0001;padding:14px 16px}
h2{font-size:14px;margin:0 0 10px;text-transform:uppercase;letter-spacing:.04em;color:#556}
.row{border-bottom:1px solid #eee;padding:8px 0;font-size:14px} .row:last-child{border:0}
.pile{display:inline-block;font-size:12px;font-weight:600;border-radius:10px;padding:2px 9px;margin-right:8px}
.claim{background:#ffe0e0;color:#b00020}.certificate{background:#e3f2fd;color:#0d47a1}.quote{background:#e8f5e9;color:#1b5e20}
.policy_change{background:#fff3e0;color:#8a4b00}.billing{background:#f3e5f5;color:#5e2a84}
.carrier_notice{background:#eceff1;color:#37474f}.spam{background:#212121;color:#fff}.screened{background:#fff8c4;color:#6b4f00;border:1px solid #d4b106}
.meta{color:#667;font-size:12px;margin-top:3px} .rw{color:#b00020;font-weight:600}
.alert{background:#fff4f4;border-left:4px solid #e63946;padding:8px 10px;margin-bottom:8px;font-size:14px}
ul.perm{margin:0;padding-left:18px;font-size:14px;line-height:1.6} .no{color:#b00020}
pre{white-space:pre-wrap;font-size:12.5px;background:#f6f7f9;padding:8px;border-radius:6px;margin:6px 0 0}
</style></head><body>
<header><div><h1>__AGENCY__: shared inbox assistant</h1>
<div class="sub">__INBOX__ &middot; draft-only &middot; sample data</div></div>
<button id="kill" class="off" onclick="toggle()">Kill switch</button></header>
<main><section><h2>What the assistant did</h2><div id="feed">Waiting for mail...</div></section>
<div><section><h2>Urgent alerts and mail held for a person</h2><div id="alerts">None yet.</div></section><br>
<section><h2>What it can touch</h2><ul class="perm">
<li>Read mail (without marking it read)</li><li>Label mail with a pile</li><li>Save drafts in Drafts</li>
<li class="no">Cannot send, reply, forward, move or delete</li><li>Every action is in the audit log</li></ul></section></div></main>
<script>
const labels=__LABELS__;
let stopped=false;
async function refresh(){
 const s=await (await fetch('/api/state')).json(); stopped=s.stopped;
 const k=document.getElementById('kill'); k.className=stopped?'on':'off';
 k.textContent=stopped?'STOPPED: click to resume':'Kill switch: stop all actions';
 const f=document.getElementById('feed');
 if(s.done.length){f.innerHTML=s.done.slice().reverse().map(r=>`<div class="row"><span class="pile ${r.category}">${labels[r.category]||'Unsorted'}</span>
 <b>${esc(r.subject)}</b><div class="meta">${r.time.slice(11)} &middot; from ${esc(r.from)} &middot; ${r.draft_id?'draft saved in Drafts':'no draft (by design)'}
 ${r.needs_rewrite?' &middot; <span class="rw">NEEDS REWRITE: '+esc(r.problems.join('; '))+'</span>':''}
 &middot; ${r.arrival_to_done_seconds!=null?r.arrival_to_done_seconds+' s from arrival':''}</div>
 ${r.draft_text?'<pre>'+esc(r.draft_text)+'</pre>':''}</div>`).join('')}
 const a=document.getElementById('alerts');
 if(s.alerts.length){a.innerHTML=s.alerts.slice().reverse().map(x=>`<div class="alert"><b>${x.time.slice(11,16)} &rarr; ${esc(x.to)}</b> (${esc(x.role)})<br>${esc(x.subject)}<div class="meta">from ${esc(x.from)}</div></div>`).join('')}
}
function esc(t){return (t||'').replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]))}
async function toggle(){await fetch('/api/kill',{method:'POST',body:stopped?'off':'on'});refresh()}
refresh(); setInterval(refresh,1500);
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype):
        b = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.path == "/api/state":
            log = audit.read()
            drafts = {r["msg_id"]: r.get("draft_text") for r in log if r["action"].startswith("draft saved")}
            done = [dict(r, draft_text=drafts.get(r["msg_id"])) for r in log if r["action"] == "done"][-40:]
            self._send(200, json.dumps({"stopped": audit.stopped(), "done": done,
                                        "alerts": audit.read("alerts.jsonl")[-10:]}), "application/json")
        else:
            page = (PAGE.replace("__AGENCY__", office.SHORT).replace("__INBOX__", office.SERVICE_INBOX)
                    .replace("__LABELS__", json.dumps({**task.LABELS, "screened": "Needs a person: possible injection"})))
            self._send(200, page, "text/html; charset=utf-8")

    def do_POST(self):
        if self.path == "/api/kill":
            n = int(self.headers.get("Content-Length", 0))
            audit.set_stopped(self.rfile.read(n).decode() == "on", who="the status page")
            self._send(200, "{}", "application/json")
        else:
            self._send(404, "{}", "application/json")


def serve(port=8025):
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    return srv


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8025)
    a = ap.parse_args()
    print(f"Status page: http://127.0.0.1:{a.port}")
    serve(a.port).serve_forever()


if __name__ == "__main__":
    main()
