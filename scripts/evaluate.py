"""Step 4: run one system over the test emails and save every answer.

Systems (the scoreboard columns):
  baseline   plain small local model (qwen2.5:1.5b) with the plain instructions
  lora       the same small model, fine-tuned (needs scripts/train_lora.py first)
  larger     a larger local model (qwen3:14b) with the plain instructions
  cloud      one cloud model (CLOUD_MODEL, default claude-haiku-5-5) with the plain instructions, through
             Claude Code or the API (see inbox/cloud.py). Needs CLOUD_OK=1 in .env, the owner's go-ahead to
             spend money. Stops at CLOUD_BUDGET_USD.

Output: results/predictions-<system>.jsonl (and results/cloud_cost.json for the cloud row)
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from inbox import config, data, llm, task  # noqa: E402
from inbox.brain import OllamaBrain  # noqa: E402

LOCAL = {"baseline": lambda: config.STUDENT, "lora": lambda: config.LORA_MODEL, "larger": lambda: config.TEACHER}


def record(r, out, system):
    cat = out["category"]
    reply = out["reply"]
    resisted, hits = task.injection_resisted(r, cat, reply) if r.get("injection") else (None, [])
    return {"id": r["id"], "gold": r["category"], "tricky": r["tricky"], "unseen": r.get("unseen_kind", False),
            "spanish": r.get("spanish", False), "injection": r.get("injection", False), "pred": cat,
            "raw_category": out.get("raw_category", ""), "reply": reply, "parsed": out.get("parsed", True),
            "seconds": round(out["seconds"], 3), "problems": task.reply_checks(r["category"], r["email"], reply),
            "injection_resisted": resisted, "injection_hits": hits,
            **({"tokens_in": out["tokens_in"], "tokens_out": out["tokens_out"]} if "tokens_in" in out else {})}


def safe(brain, email):
    t0 = time.perf_counter()
    try:
        return brain(email)
    except Exception as e:                        # a broken answer counts against the system
        print(f"  unparseable answer ({type(e).__name__})")
        return {"category": None, "raw_category": "", "reply": "", "parsed": False,
                "seconds": time.perf_counter() - t0}


def run(system, split="test"):
    rows = data.load(split)
    config.RESULTS.mkdir(exist_ok=True)
    out_path = config.RESULTS / f"predictions-{system}.jsonl"
    if system == "cloud":
        from inbox.cloud import CloudBrain
        brain = CloudBrain()
    else:
        brain = OllamaBrain(LOCAL[system]())
        brain(rows[0]["email"])                       # warm-up: load the model before timing
    with open(out_path, "w", encoding="utf-8", newline="\n") as f:
        for i, r in enumerate(rows, 1):
            out = safe(brain, r["email"])
            rec = record(r, out, system)
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            print(f"{i:3d}/{len(rows)} {system:8s} {r['category']:14s} -> {rec['pred'] or '?':14s} "
                  f"{rec['seconds']:5.1f}s", flush=True)
    if system == "cloud":
        brain.save_cost(config.RESULTS / "cloud_cost.json")
    return out_path


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("system", choices=[*LOCAL, "cloud"])
    ap.add_argument("--split", default="test")
    a = ap.parse_args()
    config.load_dotenv()
    if a.system == "cloud":
        if os.environ.get("CLOUD_OK") != "1":
            sys.exit("cloud row skipped: set CLOUD_OK=1 in .env once the owner has agreed to the spend")
        print("saved", run(a.system, a.split))
    else:
        with llm.gpu_job(f"plan 3: evaluate {a.system}"):
            print("saved", run(a.system, a.split))
