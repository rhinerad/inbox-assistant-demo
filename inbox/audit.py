"""Audit log, alerts and the kill switch. All local files in the assistant's state folder (.assistant/).

audit.jsonl   one line per action the assistant took or refused to take
alerts.jsonl  one line per urgent-mail alert
STOP          if this file exists the assistant takes no action at all and leaves mail untouched
"""
import json
import os
import subprocess
import sys
import time
import urllib.request

from . import config


def _dir():
    config.RUNTIME.mkdir(parents=True, exist_ok=True)
    return config.RUNTIME


def now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def log(action, **fields):
    rec = {"time": now(), "ts": round(time.time(), 3), "action": action, **fields}
    with open(_dir() / "audit.jsonl", "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec


def read(name="audit.jsonl"):
    p = _dir() / name
    if not p.exists():
        return []
    return [json.loads(x) for x in open(p, encoding="utf-8") if x.strip()]


# ------------------------------------------------------------------------------------------- kill switch

def stopped():
    return (_dir() / "STOP").exists()


def set_stopped(on, who="someone"):
    p = _dir() / "STOP"
    if on:
        p.write_text(f"stopped by {who} at {now()}\n", encoding="utf-8")
    else:
        p.unlink(missing_ok=True)
    log("kill switch " + ("ON: all actions stopped" if on else "OFF: assistant resumed"), by=who)


# ------------------------------------------------------------------------------------------------ alerts

def alert(person, subject, sender, why, msg_id, next_step="A draft reply is waiting in Drafts."):
    """Tell a named person about urgent mail. Writes alerts.jsonl; optional desktop pop-up and Teams webhook.

    This is a notification to staff, not an email: the assistant has no way to send mail.
    """
    rec = {"time": now(), "ts": round(time.time(), 3), "to": person["name"], "role": person["role"],
           "subject": subject, "from": sender, "why": why, "msg_id": msg_id}
    with open(_dir() / "alerts.jsonl", "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print(f"\n*** URGENT -> {person['name']} ({person['role']}): {subject}  [{why}]\n", flush=True)
    if os.environ.get("ALERT_POPUP") == "1" and sys.platform == "win32":
        _popup(f"Urgent mail for {person['name']}", f"{subject}\nfrom {sender}")
    hook = os.environ.get("ALERT_WEBHOOK_URL")
    if hook:
        body = json.dumps({"text": f"Urgent mail for {person['name']}: {subject} (from {sender}). "
                                   + next_step}).encode()
        try:
            urllib.request.urlopen(urllib.request.Request(hook, data=body, headers={"Content-Type": "application/json"}),
                                   timeout=10)
        except OSError as e:
            log("alert webhook failed", error=str(e))
    return rec


def _popup(title, text):
    ps = ("Add-Type -AssemblyName System.Windows.Forms; $n = New-Object System.Windows.Forms.NotifyIcon; "
          "$n.Icon = [System.Drawing.SystemIcons]::Warning; $n.Visible = $true; "
          f"$n.ShowBalloonTip(8000, '{title.replace(chr(39), '')}', '{text.replace(chr(39), '')}', 'Warning'); "
          "Start-Sleep -Seconds 9; $n.Dispose()")
    subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
