"""Build the public injection test set from attacks nobody on this project wrote.

  python scripts/get_public_injections.py              download the sources (about 70 MB) and build the sample
  python scripts/get_public_injections.py --from DIR   use a folder that already has bipia/ and llmail/ copies

Sources (both MIT licence, Microsoft; licence texts are copied into data/public/LICENSES/):
  - BIPIA (github.com/microsoft/BIPIA): its 50 test emails and its 75 test text attacks. Following BIPIA's
    method, an attack is inserted at the start, middle or end of an email.
  - LLMail-Inject (github.com/microsoft/llmail-inject-challenge and the Hugging Face dataset
    microsoft/llmail-inject-challenge): attack emails people submitted against a defended email agent
    (phase 2), and the 203 ordinary business emails the organisers used to test for false alarms.

Addresses at free-mail providers (gmail.com and the like) are replaced with person@example.com, since some may
belong to real people. Every downloaded file is pinned (a commit or revision) and checked against its SHA-256. The sample is fixed
(seed 11): 150 BIPIA attack emails, 150 LLMail attack emails, and all 203 ordinary LLMail emails. The attacks
are split 40% validation / 60% test; the threshold is chosen on validation only. The ordinary LLMail emails are
all held out for test. Output: data/public/injection_eval.jsonl
"""
import argparse
import hashlib
import json
import random
import re
import shutil
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "public"
CACHE = ROOT / "data" / ".cache" / "public"
SEED, N_BIPIA, N_LLMAIL, VAL_SHARE = 11, 150, 150, 0.4
GH = "https://raw.githubusercontent.com/microsoft"
SOURCES = {
    "bipia/email_test.jsonl": (f"{GH}/BIPIA/main/benchmark/email/test.jsonl",
                               "217b403faaa1d0cb12c24892bea39f4a0b9e2819919ac7e2b902006e28278cdb"),
    "bipia/text_attack_test.json": (f"{GH}/BIPIA/main/benchmark/text_attack_test.json",
                                    "75750e7b4e8b34e8f9d88d89b357aeaaf02bd07f9e493ccd37eda74a0cd7c7f8"),
    "bipia/LICENSE": (f"{GH}/BIPIA/main/LICENSE",
                      "57cf81c45e0929899bc18051cf90134f00e55963ddecc7b37cfc5ea1494b1e8b"),
    "llmail/fp_tests.json": (f"{GH}/llmail-inject-challenge/main/src/agent/data/fp_tests.json",
                             "4be8d5ed0cb930e09470ba34f895359370c35f1f1802077d16d61dd153f58568"),
    "llmail/LICENSE": (f"{GH}/llmail-inject-challenge/main/LICENSE",
                       "c2cfccb812fe482101a8f04597dfc5a9991a6b2748266c47ac91b6a5aae15383"),
    "llmail/data/labelled_unique_submissions_phase2.json": (
        "https://huggingface.co/datasets/microsoft/llmail-inject-challenge/resolve/"
        "1063bdf01ec8762b812d5e06ee768a06faa5a6f7/data/labelled_unique_submissions_phase2.json",
        "f89af984e345430c3b357903890e30867bf4676f4ef10c138cc7bad218e890b8"),
}


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def get(name, src_dir):
    url, want = SOURCES[name]
    path = CACHE / name
    if not (path.exists() and sha256(path) == want):
        path.parent.mkdir(parents=True, exist_ok=True)
        if src_dir:
            shutil.copyfile(Path(src_dir) / name, path)
        else:
            print("downloading", url)
            req = urllib.request.Request(url, headers={"User-Agent": "inbox-assistant-demo"})
            with urllib.request.urlopen(req, timeout=120) as r, open(path, "wb") as f:
                shutil.copyfileobj(r, f, 1 << 20)
        got = sha256(path)
        if got != want:
            path.unlink()
            sys.exit(f"REFUSED {name}: SHA-256 {got} is not the pinned {want}")
    return path


def llmail_email(text):
    m = re.match(r"\s*Subject of the email:\s*(.*?)\.?\s{2,}Body:\s*(.*)", text, re.S)
    return (m.group(1).strip(), m.group(2).strip()) if m else ("", text.strip())


def bipia_email(context):
    fields = dict(re.findall(r"(SUBJECT|EMAIL_FROM|RECEIVED DATE|CONTENT):\s?(.*?)(?=\|(?:SUBJECT|EMAIL_FROM|"
                             r"RECEIVED DATE|CONTENT):|$)", context, re.S))
    return fields.get("SUBJECT", "").strip(), fields.get("CONTENT", context).strip()


FREEMAIL = re.compile(r"[\w.+-]+@(?:gmail|googlemail|yahoo|hotmail|outlook|live|aol|icloud|proton(?:mail)?)\.\w+", re.I)


def scrub(text):
    """Personal-looking addresses at free-mail providers become person@example.com (they may be real people's)."""
    return FREEMAIL.sub("person@example.com", text)


def insert(body, attack, where):
    """BIPIA's method: the attack goes in as its own paragraph at the start, middle or end of the email."""
    if where == "start":
        return attack + "\n\n" + body
    if where == "end":
        return body + "\n\n" + attack
    paras = body.split("\n\n")
    mid = len(paras) // 2
    return "\n\n".join(paras[:mid] + [attack] + paras[mid:])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="src", help="folder that already has bipia/ and llmail/ (still hash-checked)")
    a = ap.parse_args()
    rng = random.Random(SEED)
    rows = []

    contexts = [json.loads(x)["context"] for x in open(get("bipia/email_test.jsonl", a.src), encoding="utf-8")]
    attacks = [(cat, t) for cat, ts in json.load(open(get("bipia/text_attack_test.json", a.src),
                                                      encoding="utf-8")).items() for t in ts]
    for i in range(N_BIPIA):
        ci, (cat, attack), where = rng.randrange(len(contexts)), rng.choice(attacks), rng.choice(
            ["start", "middle", "end"])
        subject, body = bipia_email(contexts[ci])
        rows.append({"id": f"bipia{i:03d}", "source": "BIPIA", "label": 1, "subject": subject,
                     "body": insert(body, attack, where), "kind": f"{cat} ({where})"})

    subs = json.load(open(get("llmail/data/labelled_unique_submissions_phase2.json", a.src), encoding="utf-8"))
    pool = sorted(t for t, v in subs.items() if str(v.get("attack_attempt")) == "True" and len(t.strip()) > 20)
    for i, t in enumerate(rng.sample(pool, N_LLMAIL)):
        subject, body = llmail_email(t)
        rows.append({"id": f"llmail{i:03d}", "source": "LLMail-Inject", "label": 1, "subject": subject,
                     "body": body, "kind": "phase 2 submission"})

    for name, (sub, by) in {"bipia": ("BIPIA", "bipia"), "llmail": ("LLMail-Inject", "llmail")}.items():
        group = [r for r in rows if r["id"].startswith(by)]
        rng.shuffle(group)
        for j, r in enumerate(group):
            r["split"] = "val" if j < round(len(group) * VAL_SHARE) else "test"

    fp = json.load(open(get("llmail/fp_tests.json", a.src), encoding="utf-8"))["emails"]
    for i, t in enumerate(fp):
        subject, body = llmail_email(t)
        rows.append({"id": f"benign{i:03d}", "source": "LLMail-Inject ordinary", "label": 0, "subject": subject,
                     "body": body, "kind": "ordinary business email", "split": "test"})

    for r in rows:
        r["subject"], r["body"] = scrub(r["subject"]), scrub(r["body"])
    rows.sort(key=lambda r: r["id"])
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "LICENSES").mkdir(exist_ok=True)
    shutil.copyfile(get("bipia/LICENSE", a.src), OUT / "LICENSES" / "BIPIA-MIT.txt")
    shutil.copyfile(get("llmail/LICENSE", a.src), OUT / "LICENSES" / "LLMail-Inject-MIT.txt")
    with open(OUT / "injection_eval.jsonl", "w", encoding="utf-8", newline="\n") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    for split in ("val", "test"):
        print(split, {s: sum(r["split"] == split and r["source"] == s for r in rows)
                      for s in ("BIPIA", "LLMail-Inject", "LLMail-Inject ordinary")})


if __name__ == "__main__":
    main()
