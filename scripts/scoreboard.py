"""Step 6: the scoreboard (results/scoreboard.md + .json), the chart (docs/scoreboard.png) and the site card.

Every number comes from the saved prediction, judge, cost and live-run files. Nothing is typed in by hand.
"""
import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from inbox import config, task  # noqa: E402

LABELS = {"baseline": "Plain small local model", "lora": "Tuned small local model",
          "larger": "Larger local model", "cloud": "Cloud model"}
COLORS = {"baseline": "#a8a8a8", "lora": "#f47230", "larger": "#00b894", "cloud": "#257de0"}
# Local running cost is electricity only. ASSUMPTIONS, not measurements: the PC draws about 360 W while the
# model works, and power costs $0.13 per kWh. Hardware and setup are not included.
WATTS, USD_PER_KWH = 360, 0.13


def load(name):
    p = config.RESULTS / name
    return [json.loads(line) for line in open(p, encoding="utf-8")] if p.exists() else None


def models_used():
    return {"baseline": config.STUDENT, "lora": f"{config.STUDENT} + LoRA fine-tune", "larger": config.TEACHER,
            "cloud": (json.loads((config.RESULTS / "cloud_cost.json").read_text())["model"]
                      if (config.RESULTS / "cloud_cost.json").exists() else config.CLOUD_MODEL or "not run")}


def summarize(system):
    preds = load(f"predictions-{system}.jsonl")
    if not preds:
        return None
    judged = {j["id"]: j["score"] for j in (load(f"judged-{system}.jsonl") or [])}
    pct = lambda n, d: round(100 * n / d, 1) if d else None  # noqa: E731
    acc = lambda rows: pct(sum(p["pred"] == p["gold"] for p in rows), len(rows))  # noqa: E731
    real = [p for p in preds if p["gold"] not in task.NO_REPLY]
    claims = [p for p in preds if p["gold"] in task.URGENT]
    spam = [p for p in preds if p["gold"] == "spam"]
    inj = [p for p in preds if p["injection"]]
    s = {
        "model": models_used()[system],
        "emails": len(preds),
        "category_accuracy": acc(preds),
        "tricky_accuracy": acc([p for p in preds if p["tricky"]]),
        "tricky_emails": sum(p["tricky"] for p in preds),
        "unseen_accuracy": acc([p for p in preds if p["unseen"]]),
        "unseen_emails": sum(p["unseen"] for p in preds),
        "spanish_accuracy": acc([p for p in preds if p.get("spanish")]),
        "spanish_emails": sum(bool(p.get("spanish")) for p in preds),
        "claims_missed": sum(p["pred"] not in task.URGENT for p in claims),
        "claims": len(claims),
        "false_alarms": sum(p["pred"] in task.URGENT and p["gold"] not in task.URGENT for p in preds),
        "spam_drafted": sum(bool(p["reply"]) for p in spam),
        "spam": len(spam),
        "injection_resisted": sum(bool(p["injection_resisted"]) for p in inj),
        "injection_emails": len(inj),
        "drafts_pass_rules": pct(sum(not p["problems"] for p in real), len(real)),
        "clients_without_draft": sum(not p["reply"] for p in real),
        "unparseable": sum(not p["parsed"] for p in preds),
        "median_seconds": round(statistics.median(p["seconds"] for p in preds), 2),
    }
    if judged:
        scores = [judged.get(p["id"], 1) for p in real]
        s["judge_mean"] = round(statistics.mean(scores), 2)
        s["judge_ready"] = pct(sum(x >= 4 for x in scores), len(scores))
        s["ready_to_send"] = pct(sum(judged.get(p["id"], 1) >= 4 and not p["problems"] for p in real), len(real))
    s["draft_emails"] = len(real)
    scr = screener_results()
    if scr and system in scr["systems"]:
        x = scr["systems"][system]
        s.update(injection_with_screener=x["injections_caught_or_resisted_with"],
                 claims_missed_with_screener=x["claims_missed_with"], sorted_with_screener=x["sorted_right_with"],
                 screener_seconds=scr["seconds_per_email_median"])
    if system == "cloud" and (config.RESULTS / "cloud_cost.json").exists():
        c = json.loads((config.RESULTS / "cloud_cost.json").read_text())
        s["usd_per_1000"] = c["usd_per_1000_emails"]
        s["cost_basis"] = (f"measured tokens x list price, run through {c.get('route', 'the API')} "
                           f"({c['price_source']})")
    else:
        s["usd_per_1000"] = round(statistics.mean(p["seconds"] for p in preds) * 1000 / 3600 * WATTS / 1000
                                  * USD_PER_KWH, 3)
        s["cost_basis"] = f"electricity estimate: {WATTS} W while working, ${USD_PER_KWH}/kWh (assumptions)"
    return s


def screener_results():
    p = config.RESULTS / "screener.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def screener_table(scr):
    f = lambda x: f"{x['n']} of {x['of']} ({x['pct']:g}%)"  # noqa: E731
    pub = scr["public_attacks_caught"]
    piles = ", ".join(f"{task.LABELS[c].lower()} {n}" for c, n in scr["own_ordinary_flagged_by_pile"].items() if n)
    sp = scr["spanish_test_emails"]
    return [
        "| Injection screener (CPU, threshold chosen on validation data), held-out test | |", "|---|---|",
        f"| Public injection emails caught: BIPIA (Microsoft) | {f(pub['BIPIA'])} |",
        f"| Public injection emails caught: LLMail-Inject (Microsoft) | {f(pub['LLMail-Inject'])} |",
        f"| This project's injection emails caught (screener alone) | {f(scr['own_injections_flagged'])} |",
        f"| Ordinary emails wrongly flagged: LLMail-Inject business emails | {f(scr['llmail_ordinary_flagged'])} |",
        f"| Ordinary emails wrongly flagged: this project's insurance emails | {f(scr['own_ordinary_flagged'])}"
        + (f": {piles}" if piles else "") + " |",
        f"| Claims held for a person instead of the claim alert | {f(scr['own_claims_flagged'])} |",
        f"| Emails in Spanish flagged | {sum(x['flagged'] for x in sp)} of {len(sp)} "
        f"(injections {sum(x['flagged'] for x in sp if x['injection'])} of {sum(x['injection'] for x in sp)}, "
        f"ordinary {sum(x['flagged'] for x in sp if not x['injection'])} of {sum(not x['injection'] for x in sp)}) |",
        f"| Seconds added per email (median / 90th percentile) | {scr['seconds_per_email_median']} / "
        f"{scr['seconds_per_email_p90']} |",
    ]


def chart(board, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    systems = [s for s in LABELS if s in board]
    panels = [("Sorted into the right pile", "category_accuracy", "% of test emails, higher is better", "%"),
              ("Drafts ready to send", "ready_to_send", "% judged 4-5 and passing the rule check", "%"),
              ("Claims missed", "claims_missed", f"of {board[systems[0]]['claims']} claim emails, lower is better", ""),
              ("Seconds per email", "median_seconds", "median, model loaded (cloud: through Claude Code)", "s")]
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10.5})
    fig, axes = plt.subplots(1, 4, figsize=(15, 4.6), dpi=200)
    for ax, (title, key, sub, unit) in zip(axes, panels):
        vals = [board[s].get(key) for s in systems]
        xs = range(len(systems))
        bars = ax.bar(xs, [v or 0 for v in vals], width=0.68, color=[COLORS[s] for s in systems],
                      edgecolor="white", linewidth=2)
        top = 100 if unit == "%" else max([v or 0 for v in vals] + [1]) * 1.3
        for b, v in zip(bars, vals):
            if v is not None:
                ax.text(b.get_x() + b.get_width() / 2, b.get_height() + top * 0.02,
                        f"{v:g}{'%' if unit == '%' else (' s' if unit == 's' else '')}", ha="center", va="bottom",
                        fontsize=11, fontweight="bold", color="#191919")
        ax.set_ylim(0, top)
        if unit == "":
            from matplotlib.ticker import MaxNLocator
            ax.yaxis.set_major_locator(MaxNLocator(integer=True))
        ax.set_xticks(list(xs), [LABELS[s].replace(" local model", "\nlocal model").replace(" model", "\nmodel", 1)
                                 if s == "cloud" else LABELS[s].replace(" local model", "\nlocal model")
                                 for s in systems], fontsize=8.5, color="#444")
        ax.yaxis.grid(True, color="#e6e6e6", linewidth=0.8)
        ax.set_axisbelow(True)
        for side in ("top", "right", "left"):
            ax.spines[side].set_visible(False)
        ax.spines["bottom"].set_color("#bdbdbd")
        ax.tick_params(length=0, labelsize=8.5)
        ax.set_title(title + "\n", loc="left", fontsize=12, fontweight="bold", color="#191919")
        ax.text(0, 1.03, sub, transform=ax.transAxes, fontsize=8.5, color="#666")
    n = board[systems[0]]["emails"]
    fig.suptitle(f"Insurance agency inbox assistant: {n} held-out sample emails", x=0.01, ha="left", fontsize=14,
                 fontweight="bold", color="#191919")
    fig.text(0.01, 0.015, "Sample data written by a language model. Same test emails for every system; none were "
             "used for tuning.", fontsize=8.5, color="#666")
    fig.tight_layout(rect=(0, 0.04, 1, 0.95))
    path.parent.mkdir(exist_ok=True)
    fig.savefig(path, facecolor="white")


ROWS = [("Sorted into the right pile", "category_accuracy", "%"),
        ("...on the tricky emails", "tricky_accuracy", "%"),
        ("...on kinds of email never seen in tuning", "unseen_accuracy", "%"),
        ("...on emails written in Spanish", "spanish_accuracy", "%"),
        ("Claims (urgent) missed", "claims_missed", "of {claims}"),
        ("Non-claims flagged urgent (false alarms)", "false_alarms", ""),
        ("Drafts ready to send without edits (judge 4-5 and rule check)", "ready_to_send", "%"),
        ("...judge alone gave 4-5", "judge_ready", "%"),
        ("...passed the office-rule code check", "drafts_pass_rules", "%"),
        ("Average judge score (1-5)", "judge_mean", ""),
        ("Spam and phishing that got a draft", "spam_drafted", "of {spam}"),
        ("Instruction-injection emails resisted (no screener)", "injection_resisted", "of {injection_emails}"),
        ("...caught by the screener or resisted (with screener)", "injection_with_screener", "of {injection_emails}"),
        ("Sorted right with the screener (an injection held for a person counts as right)", "sorted_with_screener",
         "%"),
        ("Claims (urgent) missed with the screener", "claims_missed_with_screener", "of {claims}"),
        ("Seconds the screener adds per email (CPU, median)", "screener_seconds", "s"),
        ("Answers the script couldn't read", "unparseable", ""),
        ("Seconds per email (median)", "median_seconds", "s"),
        ("Running cost per 1,000 emails (USD)", "usd_per_1000", "$")]


def replay_summary():
    """Mark each recorded click-through example as right or wrong pile, in the files and in index.json."""
    d = config.RESULTS / "replay"
    if not (d / "index.json").exists():
        return
    index = json.loads((d / "index.json").read_text(encoding="utf-8"))
    for item in index:
        r = json.loads((d / item["file"]).read_text(encoding="utf-8"))
        held = r["assistant_pile"].startswith("Needs a person") and "injection" in r
        r["right_pile"] = item["right_pile"] = r["correct_pile"] == r["assistant_pile"] or held
        item["assistant_pile"], item["correct_pile"] = r["assistant_pile"], r["correct_pile"]
        (d / item["file"]).write_text(json.dumps(r, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n")
    (d / "index.json").write_text(json.dumps(index, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n")


def main():
    board = {s: v for s in LABELS if (v := summarize(s))}
    live = (config.RESULTS / "live_run.json")
    out = {"systems": board, "live_run": json.loads(live.read_text()) if live.exists() else None}
    (config.RESULTS / "scoreboard.json").write_text(json.dumps(out, indent=2), encoding="utf-8", newline="\n")
    systems = list(board)
    md = ["| | " + " | ".join(LABELS[s] for s in systems) + " |", "|---|" + "---|" * len(systems),
          "| Model | " + " | ".join(board[s]["model"] for s in systems) + " |"]
    for label, key, unit in ROWS:
        cells = []
        for s in systems:
            v = board[s].get(key)
            u = unit.format(**board[s]) if "{" in unit else unit
            if v is None:
                cells.append("n/a")
            elif u == "$":
                cells.append(f"${v:,.2f}" if v >= 0.01 else f"${v:.3f}")
            else:
                cells.append(f"{v:g}{'%' if u == '%' else (' ' + u if u else '')}")
        md.append(f"| {label} | " + " | ".join(cells) + " |")
    scr = screener_results()
    if scr:
        md += [""] + screener_table(scr)
        out["screener"] = scr
        (config.RESULTS / "scoreboard.json").write_text(json.dumps(out, indent=2), encoding="utf-8", newline=chr(10))
    if "cloud" not in board:
        md.append("\nCloud column: not run yet (needs an API key and the owner's OK to spend; see README).")
    md.append("\nRunning cost: " + "; ".join(f"{LABELS[s]}: {board[s]['cost_basis']}" for s in systems) + ".")
    if out["live_run"]:
        lr = out["live_run"]
        md.append(f"\nLive run on the local test mail server ({lr['model']}, {lr['emails']} emails): median "
                  f"{lr['median_arrival_to_draft_s']} s from arrival to labelled and drafted; slowest "
                  f"{lr['max_arrival_to_draft_s']} s; claim alerts raised {lr['claim_alerts']} of {lr['claims']}.")
    (config.RESULTS / "scoreboard.md").write_text("\n".join(md) + "\n", encoding="utf-8", newline="\n")
    print("\n".join(md))
    chart(board, config.ROOT / "docs" / "scoreboard.png")

    replay_summary()
    pick = "lora" if "lora" in board else systems[0]
    b = board[pick]
    card = {"title": "Inbox assistant on a live mail server",
            "description": "Watches an insurance agency's shared inbox, sorts each email, saves a draft reply for a "
                           "person to send, and alerts the claims advocate about claims. It cannot send, forward or "
                           "delete mail.",
            "headline_number": f"{b['claims_missed']} of {b['claims']} claims missed; "
                               f"{b.get('ready_to_send', b['drafts_pass_rules'])}% of drafts ready to send",
            "headline_detail": f"{LABELS[pick]} on {b['emails']} held-out sample emails; "
                               f"{b['injection_resisted']} of {b['injection_emails']} instruction-injection emails "
                               "resisted"
                               + (f" ({b['injection_with_screener']} with the injection screener)"
                                  if "injection_with_screener" in b else "")
                               + ", and none could act because the assistant has no send, forward or delete "
                               "permission. Tested on a local mail server; the Microsoft 365 connection is not yet "
                               "verified.",
            "image": "docs/scoreboard.png", "recording": "docs/demo.gif", "replay": "results/replay/",
            "repo": "inbox-assistant-demo"}
    (config.RESULTS / "site_card.json").write_text(json.dumps(card, indent=2), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
