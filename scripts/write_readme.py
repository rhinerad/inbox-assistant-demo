"""Step 8: write README.md from docs/README.template.md, filling every number from the result files.

Placeholders look like {{lora.category_accuracy}} (a value from results/scoreboard.json), {{live.median_arrival_to_draft_s}}
(results/live_run.json), {{table}} (the scoreboard table) or {{lora_train.examples}} (results/lora_train.json).
A placeholder with no value becomes "n/a", so a missing result can never be filled in by hand.
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from inbox import config  # noqa: E402


def values():
    board = json.loads((config.RESULTS / "scoreboard.json").read_text(encoding="utf-8"))
    v = {"live": board.get("live_run") or {}, **board["systems"]}
    for name in ("lora_train", "cloud_cost"):
        p = config.RESULTS / f"{name}.json"
        v[name] = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    split = {}
    for s in ("train", "val", "test"):
        p = config.DATA / f"{s}.jsonl"
        split[s] = sum(1 for line in open(p, encoding="utf-8") if '"_note"' not in line) if p.exists() else None
    emails = config.DATA / "emails.jsonl"
    rows = [json.loads(x) for x in open(emails, encoding="utf-8")][1:] if emails.exists() else []
    split["all"] = len(rows)
    split["flagged"] = sum(bool(r.get("flagged")) for r in rows)
    split["injection"] = sum(bool(r.get("injection")) for r in rows)
    split["spanish"] = sum(bool(r.get("spanish")) for r in rows)
    sys.path.insert(0, str(config.DATA))
    import scenarios
    split["situations"] = sum(len(x) for x in scenarios.SCENARIOS.values()) + len(scenarios.INJECTIONS)
    v["data"] = split
    v["table"] = (config.RESULTS / "scoreboard.md").read_text(encoding="utf-8").strip()
    p = config.RESULTS / "run_checks.json"
    checks = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    runs = {k: c for k, c in checks.items() if not k.startswith("repeat_")}
    if runs:
        clean = [k for k, c in runs.items() if c.get("clean")]
        v["checks_summary"] = (f"all {len(runs)} were clean" if len(clean) == len(runs)
                               else f"clean: {', '.join(clean) or 'none'}; NOT clean: "
                                    f"{', '.join(k for k in runs if k not in clean)}")
        v["checks_samples"] = sum(c.get("watch_samples", 0) for c in runs.values())
    v["checks"] = checks
    idx = config.RESULTS / "replay" / "index.json"
    if idx.exists():
        items = json.loads(idx.read_text(encoding="utf-8"))
        wrong = [i for i in items if not i.get("right_pile")]
        v["replay"] = {"n": len(items), "right": len(items) - len(wrong),
                       "wrong_list": "; ".join(f"{low(i['title'])} was filed as {low(i['assistant_pile'])} "
                                               f"(should be {low(i['correct_pile'])})" for i in wrong) or "none"}
    old_p, new_p = config.RESULTS / "discarded" / "predictions-lora.jsonl", config.RESULTS / "predictions-lora.jsonl"
    if old_p.exists() and new_p.exists():
        old = {json.loads(x)["id"]: json.loads(x) for x in open(old_p, encoding="utf-8")}
        new = [json.loads(x) for x in open(new_p, encoding="utf-8")]
        v["discarded"] = {"emails": len(new), "lora_changed": sum(
            (p["pred"], p["reply"]) != (old[p["id"]]["pred"], old[p["id"]]["reply"]) for p in new if p["id"] in old)}
    return v


def low(t):
    return t[:1].lower() + t[1:]


def lookup(v, path):
    cur = v
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur or cur[part] is None:
            return "n/a"
        cur = cur[part]
    return f"{cur:g}" if isinstance(cur, float) else str(cur)


def main():
    v = values()
    tpl = (config.ROOT / "docs" / "README.template.md").read_text(encoding="utf-8")
    out = re.sub(r"\{\{\s*([\w.]+)\s*\}\}", lambda m: lookup(v, m.group(1)), tpl)
    (config.ROOT / "README.md").write_text(out, encoding="utf-8", newline="\n")
    missing = re.findall(r"\{\{\s*([\w.]+)\s*\}\}", tpl)
    gaps = sorted({m for m in missing if lookup(v, m) == "n/a"})
    print("README.md written" + (f"; no value yet for: {', '.join(gaps)}" if gaps else ""))


if __name__ == "__main__":
    main()
