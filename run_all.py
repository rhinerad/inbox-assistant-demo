"""One command for the whole scored evaluation: python run_all.py

Steps that already have output are skipped, so you can stop and re-run, and a fresh clone (which has the
results in it) just rebuilds the scoreboard from the saved files. Pass --fresh to redo everything.
The fine-tune step needs a separate Python with Unsloth: set TRAIN_PYTHON to it (see README).
The cloud row runs only when .env has CLOUD_OK=1 (it spends money); a fresh clone has its saved results.
"""
import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from inbox import config  # noqa: E402

PY = sys.executable
TRAIN_PY = os.environ.get("TRAIN_PYTHON", PY)


def steps():
    config.load_dotenv()
    cloud = os.environ.get("CLOUD_OK") == "1"
    s = [
        ("write the sample data", [PY, "scripts/generate_data.py"], "data/test.jsonl"),
        ("prepare fine-tune data", [PY, "scripts/prepare_finetune.py"], "data/finetune.jsonl"),
        ("fine-tune (LoRA)", [TRAIN_PY, "scripts/train_lora.py"], "results/lora_train.json"),
        ("score: plain small model", [PY, "scripts/evaluate.py", "baseline"], "results/predictions-baseline.jsonl"),
        ("score: tuned small model", [PY, "scripts/evaluate.py", "lora"], "results/predictions-lora.jsonl"),
        ("score: larger local model", [PY, "scripts/evaluate.py", "larger"], "results/predictions-larger.jsonl"),
    ]
    if cloud:
        s.append(("score: cloud model", [PY, "scripts/evaluate.py", "cloud"], "results/predictions-cloud.jsonl"))
    s += [
        ("judge the drafts", [PY, "scripts/judge_replies.py", "baseline", "lora", "larger"] + (["cloud"] if cloud else []),
         "results/judged-larger.jsonl"),
        ("live run on the test mail server", [PY, "scripts/live_run.py"], "results/live_run.json"),
        ("public injection test set (downloads BIPIA and LLMail-Inject)", [PY, "scripts/get_public_injections.py"],
         "data/public/injection_eval.jsonl"),
        ("injection screener model (downloads about 750 MB)", [PY, "scripts/get_screener.py"],
         "results/screener.json"),
        ("score the injection screener (CPU)", [PY, "scripts/eval_screener.py"], "results/screener.json"),
        ("replay example: an email the screener holds", [PY, "scripts/replay_screened.py"],
         "results/replay/07-screened-injection.json"),
        ("scoreboard, chart and site card", [PY, "scripts/scoreboard.py"], None),
        ("README numbers", [PY, "scripts/write_readme.py"], None),
    ]
    return s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fresh", action="store_true")
    a = ap.parse_args()
    for name, cmd, done in steps():
        if done and not a.fresh and (ROOT / done).exists():
            print(f"== skip: {name} ({done} exists)")
            continue
        print(f"== {name}", flush=True)
        subprocess.run(cmd, cwd=ROOT, check=True)


if __name__ == "__main__":
    main()
