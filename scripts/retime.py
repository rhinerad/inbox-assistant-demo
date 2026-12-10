"""Re-measure seconds per email for a local system, when an earlier run was slowed by other jobs on the GPU.

Runs the system over the test emails again (same model, temperature 0, same seed). If every pile and draft
comes out the same as in results/predictions-<system>.jsonl, only the "seconds" values are replaced and the
judge grades stay valid. If anything differs, nothing is changed and the differences are listed.

  python scripts/retime.py lora larger
"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from inbox import config, data, llm  # noqa: E402
from inbox.brain import OllamaBrain  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
from evaluate import LOCAL  # noqa: E402


def retime(system):
    path = config.RESULTS / f"predictions-{system}.jsonl"
    old = [json.loads(x) for x in open(path, encoding="utf-8")]
    rows = {r["id"]: r for r in data.load("test")}
    brain = OllamaBrain(LOCAL[system]())
    brain(rows[old[0]["id"]]["email"])                   # warm-up
    new_secs, diffs = {}, []
    for p in old:
        t0 = time.perf_counter()
        out = brain(rows[p["id"]]["email"])
        new_secs[p["id"]] = round(time.perf_counter() - t0, 3)
        if out["category"] != p["pred"] or out["reply"] != p["reply"]:
            diffs.append(p["id"])
    checks_path = config.RESULTS / "run_checks.json"
    checks = json.loads(checks_path.read_text(encoding="utf-8")) if checks_path.exists() else {}
    checks[f"repeat_{system}"] = {"emails": len(old), "answers_changed": len(diffs), "ids": diffs,
                                  "note": "second run of the same model on the same emails, temperature 0"}
    checks_path.write_text(json.dumps(checks, indent=2), encoding="utf-8", newline=chr(10))
    if diffs:
        print(f"{system}: {len(diffs)} answers differ from the saved run ({diffs[:8]}); timings NOT replaced")
        return False
    for p in old:
        p["seconds"] = new_secs[p["id"]]
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for p in old:
            f.write(json.dumps(p, ensure_ascii=False) + "\n")
    print(f"{system}: all {len(old)} answers identical; timings replaced")
    return True


if __name__ == "__main__":
    with llm.gpu_job("plan 3: re-time " + " ".join(sys.argv[1:])):
        for s in sys.argv[1:]:
            retime(s)
