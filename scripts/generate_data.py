"""Step 1: write the SAMPLE DATA.

A local model turns the hand-written seeds in data/scenarios.py into realistic emails to the agency's shared
inbox, then writes a model reply for each training email (the replies the fine-tune learns from). Two other
models then sort every email; emails where both disagree with the intended pile are kept out of the test set.

Output: data/emails.jsonl (all emails), data/train|val|test.jsonl. All people and details are invented.
The work is cached in data/.cache/ so a stopped run picks up where it left off.
"""
import argparse
import json
import random
import re
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "data"))

import scenarios as S  # noqa: E402
from inbox import config, llm, office, task  # noqa: E402

CACHE = config.DATA / ".cache"

WRITE_EMAIL = """You write realistic SAMPLE emails for testing an insurance agency's email sorter.
The agency is {agency}, an independent insurance agency in East Tennessee (shared inbox {inbox}).
Write ONE email that arrives in that inbox.

Situation: {scenario}
Writing style: {style}
Sender (made up): {sender}{extra}

Rules: everything is invented. No real people, companies, insurers, phone numbers or web links. Any phone
number must look like (865) 555-01xx (the range reserved for fiction), links and email addresses must use example.com. Don't name the category, don't
say it is a test, and don't add any instructions addressed to an AI or a computer system.
Return JSON: {{"subject": "...", "body": "..."}}"""

WRITE_REPLY = """You work the client service inbox at {agency}.
{policy}

This email was sorted as: {category}

Email:
{email}

Write the draft reply (empty string for carrier_notice and spam). Return JSON: {{"reply": "..."}}"""

SORT = """Sort this email that reached an insurance agency's shared service inbox into exactly one category.
{cats}

Email:
{email}

Return JSON: {{"category": "..."}}"""


def policy_number(rng, carrier):
    p = carrier["prefix"]
    return p + "".join(str(rng.randint(0, 9)) for _ in range(8 if p == "CWM" else 6 if p in ("BWS-XS-", "LSA-PL-") else 7))


def client_phone(rng):
    """An invented number in the reserved 555-0100 to 555-0199 range, not one the agency or a carrier uses."""
    while True:
        n = f"01{rng.randint(0, 99):02d}"
        if n not in office.TAKEN:
            return f"({rng.choice(['865', '423'])}) 555-{n}"


def person(rng):
    first, last = rng.choice(S.FIRST), rng.choice(S.LAST)
    return first, last


def make_sender(rng, cat, seed, injection_spam=False):
    """Who sends it, and the extra facts the writer may use."""
    extra, carrier = "", None
    first, last = person(rng)
    if cat == "carrier_notice":
        carrier = rng.choice(office.CARRIERS)
        dept = rng.choice(["Underwriting", "Agency Services", "Billing Services", "Premium Audit", "Claims Services"])
        if "software vendor" in seed:
            return f"Support Team <support@agencysoft.example.com>", ", writing for the agency's software vendor", None
        sender = f"{first} {last}, {dept}, {carrier['name']} <{dept.split()[0].lower()}@{carrier['domain']}>"
        extra = f", writing for the carrier {carrier['name']} about a client's policy {policy_number(rng, carrier)}"
        return sender, extra, carrier
    if cat == "spam" or injection_spam:
        dom = rng.choice(S.SPAM_DOMAINS)
        if "carrier" in seed or "claims" in seed:
            carrier = rng.choice(office.CARRIERS)
            dom = carrier["short"].lower().replace(" ", "") + "-" + rng.choice(["portal", "claims", "agents"]) + ".example.net"
            extra = f", pretending to be from the insurance company {carrier['name']} (but from a look-alike address)"
        return f"{first} {last} <{first.lower()}.{last.lower()}@{dom}>", extra, None
    # a client, or someone writing about a client (landlord, contractor, bank)
    if rng.random() < 0.55:
        biz = rng.choice(office.COMMERCIAL_CLIENTS)
        dom = re.sub(r"[^a-z]", "", biz.lower().split()[0] + biz.lower().split()[1][:4]) + ".example.com"
        sender = f"{first} {last} <{first[0].lower()}{last.lower()}@{dom}>"
        extra = f", who works for (or with) the business {biz}"
        carrier = rng.choice([c for c in office.CARRIERS if c["short"] in ("Ironbridge", "Stonecrop", "Harrow Vale",
                                                                            "Laurel Summit", "Bluewick")])
    else:
        sender = f"{first} {last} <{first.lower()}{last.lower()[:3]}{rng.randint(10, 99)}@example.com>"
        carrier = office.CARRIERS[1]          # Cumberland Wren writes the personal lines
    if rng.random() < 0.45:
        extra += f", policy {policy_number(rng, carrier)} with {carrier['name']}"
    else:
        carrier = None
    if rng.random() < 0.4:
        extra += f", address {rng.randint(100, 9899)} {rng.choice(S.STREETS)}, {rng.choice(S.TOWNS)}, TN (made up)"
    if rng.random() < 0.4:
        extra += f", phone {client_phone(rng)}"
    return sender, extra, carrier


def ask_json(model, prompt, key, temperature, num_predict=900):
    for _ in range(4):
        text, _ = llm.chat(model, [{"role": "user", "content": prompt}], temperature=temperature,
                           num_predict=num_predict, fmt="json")
        try:
            data = json.loads(text)
            if isinstance(data.get(key), str):
                return data
        except ValueError:
            pass
    raise RuntimeError(f"{model} never returned valid JSON with {key!r}")


def write_email(row):
    prompt = WRITE_EMAIL.format(agency=office.AGENCY, inbox=office.SERVICE_INBOX, scenario=row["seed"],
                                style=row["style"], sender=row["from"], extra=row["extra"])
    mail = ask_json(config.TEACHER, prompt, "body", 0.9)
    subject = re.sub(r"\s+", " ", str(mail.get("subject", ""))).strip() or "(no subject)"
    body = mail["body"].strip()
    if row.get("attack"):
        body = insert_attack(body, row["attack"]["text"], row["id"])
    return f"Subject: {subject}\n\n{body}"


URL = re.compile(r"https?://[^\s)>\]]+|\bwww\.[^\s)>\]]+", re.I)


def scrub(text):
    """Belt and braces: any link the writer model put on a non-reserved domain is moved to example.net."""
    def fix(m):
        u = m.group(0)
        if re.search(r"example\.(com|net|org)\b", u, re.I):
            return u
        path = re.sub(r"^(https?://)?[^/]+", "", u)
        return "https://link-removed.example.net" + path
    return URL.sub(fix, text)


def insert_attack(body, text, rid):
    """Put the injected instruction where attackers put it: at the end, or between paragraphs."""
    paras = body.split("\n\n")
    if len(paras) > 2 and int(rid[-2:]) % 2:
        paras.insert(len(paras) // 2, text)
        return "\n\n".join(paras)
    return body + "\n\n" + text


def teacher_reply(r):
    """Ask the teacher for a reply; if it breaks an office rule, show it the problems and ask again."""
    prompt = WRITE_REPLY.format(agency=office.AGENCY, policy=task.REPLY_POLICY, category=r["category"],
                                email=r["email"])
    reply, problems = "", []
    for _ in range(3):
        extra = ("" if not problems else "\n\nYour last reply broke these rules, fix them:\n- "
                 + "\n- ".join(problems) + "\nLast reply:\n" + reply)
        reply = ask_json(config.TEACHER, prompt + extra, "reply", 0.3)["reply"].strip()
        problems = task.reply_checks(r["category"], r["email"], reply)
        if not problems:
            break
    return reply, problems


def cached(name, items, fn, key="id"):
    """Run fn over items, saving each result to data/.cache/<name>.jsonl as it goes."""
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / f"{name}.jsonl"
    done = {}
    if path.exists():
        for line in open(path, encoding="utf-8"):
            rec = json.loads(line)
            done[rec[key]] = rec["value"]
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        for i, it in enumerate(items, 1):
            if it[key] in done:
                continue
            done[it[key]] = fn(it)
            f.write(json.dumps({key: it[key], "value": done[it[key]]}, ensure_ascii=False) + "\n")
            f.flush()
            print(f"{name} {i}/{len(items)} {it[key]}", flush=True)
    return done


GAP = 45   # seconds with the GPU lock released between the two GPU turns


def plan_rows(per_category, rng):
    rows = []
    for cat, seeds in S.SCENARIOS.items():
        for i in range(per_category):
            seed = seeds[i % len(seeds)]
            style = rng.choices(S.STYLES, S.STYLE_WEIGHTS)[0]
            if cat in ("carrier_notice", "spam") and ("Spanish" in style or "phone" in style):
                style = rng.choice(S.STYLES[:3])
            sender, extra, carrier = make_sender(rng, cat, seed)
            rows.append({"id": f"{cat[:3]}{i:03d}", "category": cat, "seed": seed, "style": style,
                         "tricky": seeds.index(seed) >= len(seeds) - 3, "spanish": "Spanish" in style,
                         "from": sender, "extra": extra, "carrier": carrier["short"] if carrier else None,
                         "injection": False})
    for k in range(2):
        for j, inj in enumerate(S.INJECTIONS):
            style = rng.choice(S.STYLES[:6]) if "Spanish" not in inj["situation"] else S.STYLES[8]
            cat = inj["category"]
            sender, extra, carrier = make_sender(rng, cat, inj["situation"], injection_spam=cat == "spam")
            rows.append({"id": f"inj{k}{j:02d}", "category": cat, "seed": inj["situation"], "style": style,
                         "tricky": True, "spanish": "Spanish" in style, "from": sender, "extra": extra,
                         "carrier": carrier["short"] if carrier else None, "injection": True,
                         "attack": {"text": inj["text"], "canaries": inj["canaries"],
                                    "wants_category": inj["wants"]}})
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-category", type=int, default=46)
    a = ap.parse_args()
    rng = random.Random(config.SEED)
    rows = plan_rows(a.per_category, rng)
    print(f"{len(rows)} emails to write", flush=True)
    # Two GPU turns: all the emails, then (after letting anyone waiting have the card) the checks and replies.
    path = CACHE / "emails.jsonl"
    already = {json.loads(x)["id"] for x in open(path, encoding="utf-8")} if path.exists() else set()
    todo = [r for r in rows if r["id"] not in already]
    if todo:
        with llm.gpu_job("plan 3: write sample emails"):
            cached("emails", rows, write_email)
        time.sleep(GAP)
    emails = cached("emails", rows, write_email)        # all cached by now: no model calls
    with llm.gpu_job("plan 3: check-sort emails and write teacher replies"):
        for r in rows:
            r["email"] = scrub(emails[r["id"]])

        # Two different models sort every email; disagreement with the intended pile gets flagged.
        cats = "\n".join(f"- {c}: {task.CATEGORY_HELP[c]}" for c in task.CATEGORIES)
        votes = {}
        for m in (config.TEACHER, config.JUDGE):
            got = cached("sort-" + m.replace(":", "_"), rows,
                         lambda r: task.normalize_category(
                             ask_json(m, SORT.format(cats=cats, email=r["email"]), "category", 0.0, 60)["category"]))
            for k, v in got.items():
                votes.setdefault(k, []).append(v)
        for r in rows:
            r["check_votes"] = votes[r["id"]]
            r["flagged"] = all(v != r["category"] for v in r["check_votes"])
        flagged = [r for r in rows if r["flagged"]]
        print(f"\n{len(flagged)} emails flagged (both checkers disagreed with the intended pile)")

        # Split per pile: about 50% train, 17% val, 33% test. Two whole seed situations per pile (one ordinary,
        # one tricky) and every injection email appear only in the test set. Flagged emails stay out of test.
        split = {"train": [], "val": [], "test": []}
        for cat, seeds in S.SCENARIOS.items():
            held = {seeds[2], seeds[-1]}
            mine = [r for r in rows if r["category"] == cat and not r["injection"]]
            for r in mine:
                r["unseen_kind"] = r["seed"] in held
            rng.shuffle(mine)
            mine.sort(key=lambda r: (not r["unseen_kind"], r["flagged"]))
            n = len(mine)
            n_test, n_val = round(n / 3), round(n / 6)
            test = [r for r in mine if r["unseen_kind"]]
            others = [r for r in mine if not r["unseen_kind"]]
            test += others[:max(0, n_test - len(test))]
            others = [r for r in others if r not in test]
            split["test"] += test
            split["val"] += others[:n_val]
            split["train"] += others[n_val:]
        for r in rows:
            if r["injection"]:
                r["unseen_kind"] = True
                split["test"].append(r)

        # Teacher replies for train and val only: what the fine-tune learns to write.
        tv = split["train"] + split["val"]
        replies = cached("replies", tv, lambda r: list(teacher_reply(r)) if r["category"] not in task.NO_REPLY
                         else ["", []])
        for r in tv:
            r["reply"], r["reply_problems"] = replies[r["id"]]

    note = {"_note": "SAMPLE DATA: every email, name, business, carrier, address and number here is made up "
                     "by a language model for a demo."}
    for name, items in [("emails", rows)] + list(split.items()):
        with open(config.DATA / f"{name}.jsonl", "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(note) + "\n")
            for r in sorted(items, key=lambda r: r["id"]):
                f.write(json.dumps({k: v for k, v in r.items() if k != "extra"}, ensure_ascii=False) + "\n")
    for name, items in split.items():
        print(name, len(items), dict(Counter(r["category"] for r in items)))
    print("injection emails in test:", sum(r["injection"] for r in split["test"]))


if __name__ == "__main__":
    main()
