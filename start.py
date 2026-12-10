"""One command to see the assistant work, with no real mail account:

  python start.py            start the local test mail server, the assistant and the status page,
                             then drop the sample emails in examples/inbox/ into the inbox one by one
  python start.py --fresh    the same, starting from an empty mailbox and audit log
  python start.py --no-demo  start everything but deliver nothing (deliver mail yourself with testserver/deliver.py)

Open http://127.0.0.1:8025 to watch, or point a mail client (Thunderbird) at the test server: IMAP, 127.0.0.1,
port 1144, no encryption (that port is already logged in, for local demos only). Ctrl+C stops it all.
"""
import argparse
import email
import email.utils
import json
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from inbox import assistant, audit, config, dashboard, screener  # noqa: E402
from inbox.brain import OllamaBrain, pick_local_model  # noqa: E402
from testserver import deliver  # noqa: E402

STORE = ROOT / ".mailstore"


def wait_port(port, timeout=20):
    t0 = time.time()
    while time.time() - t0 < timeout:
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.2)
    raise SystemExit(f"test mail server didn't start on port {port}")


def feed(files, gap, to):
    time.sleep(3)
    for f in files:
        msg = email.message_from_bytes(Path(f).read_bytes())
        del msg["Date"]
        msg["Date"] = email.utils.formatdate(localtime=True)   # the sample mail arrives now
        deliver.drop(msg.as_bytes(), STORE)
        print(f"{audit.now()}  (new mail arrived: {Path(f).stem})", flush=True)
        time.sleep(gap)


def main():
    config.load_dotenv()
    ap = argparse.ArgumentParser()
    ap.add_argument("--fresh", action="store_true")
    ap.add_argument("--no-demo", action="store_true")
    ap.add_argument("--no-screener", action="store_true", help="skip the injection screener (CPU classifier)")
    ap.add_argument("--gap", type=float, default=8.0, help="seconds between demo emails")
    ap.add_argument("--model")
    ap.add_argument("--port", type=int, default=1143)
    ap.add_argument("--web-port", type=int, default=8025)
    ap.add_argument("--client-port", type=int, default=1144,
                    help="pre-logged-in port for a local mail client such as Thunderbird (0 to turn off)")
    ap.add_argument("--stop-after", type=int, help="exit after handling this many emails (for tests)")
    a = ap.parse_args()
    if a.fresh:
        shutil.rmtree(STORE, ignore_errors=True)
        shutil.rmtree(config.RUNTIME, ignore_errors=True)

    server = subprocess.Popen([sys.executable, "-m", "testserver.imap_server", "--store", str(STORE),
                               "--port", str(a.port)] + (["--client-port", str(a.client_port)] if a.client_port else []),
                              cwd=ROOT)
    try:
        wait_port(a.port)
        login = json.loads((STORE / "test-login.json").read_text(encoding="utf-8"))
        web = dashboard.serve(a.web_port)
        threading.Thread(target=web.serve_forever, daemon=True).start()
        mailbox = assistant.connect_imap(f"127.0.0.1:{a.port}", STORE / "test-login.json")
        model = pick_local_model(a.model)
        brain = OllamaBrain(model)
        scr = None if a.no_screener else screener.load()
        print(f"\nTest mail server: 127.0.0.1:{a.port} (login in .mailstore/test-login.json)\n"
              f"Mail client port: 127.0.0.1:{a.client_port} (IMAP, no encryption, already logged in; local demo only)\n"
              f"Status page:      http://127.0.0.1:{a.web_port}\n"
              f"Model:            {model} (local, through Ollama)\n"
              f"Injection screen: "
              f"{'on (CPU), threshold ' + str(round(scr.threshold, 3)) if scr else 'off (install: python scripts/get_screener.py)'}\n"
              f"Draft-only: the assistant can read, label and save drafts. It cannot send, forward or delete.\n"
              f"Kill switch:      python -m inbox.killswitch on   (or the button on the status page)\n", flush=True)
        brain.warm_up()
        if not a.no_demo:
            files = sorted((ROOT / "examples" / "inbox").glob("*.eml"))
            threading.Thread(target=feed, args=(files, a.gap, login["user"]), daemon=True).start()
            if a.stop_after is None and not files:
                print("examples/inbox/ is empty; deliver mail with: python -m testserver.deliver <file.eml>")
        assistant.run(mailbox, brain, poll=1.0, stop_after=a.stop_after, screener=scr)
        mailbox.close()
    finally:
        server.terminate()


if __name__ == "__main__":
    main()
