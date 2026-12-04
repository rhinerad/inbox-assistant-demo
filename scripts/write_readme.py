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
    return v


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
