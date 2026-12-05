"""Score one local system and judge its drafts in a single hold of the shared GPU, and prove the run was clean.

While it runs, a watcher asks Ollama every 5 seconds which models are loaded. Any model that is not this run's
(the system's model, or the judge while judging) is recorded. The result goes to results/run_checks.json, and
a run with any foreign model loaded is marked "not clean" so it can be redone.

Why this exists: on the build day the first local runs were made while other projects were using the same
Ollama server outside the shared lock. Models were swapped in and out, timings were inflated, and re-running
the tuned model changed 49 of its 133 answers. Those runs were discarded and redone with this script.

  python scripts/clean_run.py baseline        (then lora, then larger: one system per hold)
"""
import json
import sys
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from inbox import config, data, llm, task  # noqa: E402

CHECKS = config.RESULTS / "run_checks.json"


def loaded():
    with urllib.request.urlopen(config.OLLAMA_URL + "/api/ps", timeout=20) as r:
        return [m["name"] for m in json.load(r).get("models", [])]


class Watcher(threading.Thread):
    def __init__(self, allowed):
        super().__init__(daemon=True)
        self.allowed, self.foreign, self.samples, self.stop = set(allowed), set(), 0, False

    def run(self):
        while not self.stop:
            try:
                names = loaded()
                self.samples += 1
                self.foreign |= {n for n in names if n not in self.allowed}
            except OSError:
                pass
            time.sleep(5)


def main(system):
    import evaluate
    import judge_replies

    model = evaluate.LOCAL[system]()
    mine = {model, model + ":latest", config.JUDGE, config.JUDGE + ":latest"}
    with llm.gpu_job(f"plan 3: clean run {system} + judge"):
        import os
        os.environ["SKIP_GPU_LOCK"] = "1"          # this process already holds the lock
        before = loaded()
        if any(n not in mine for n in before):
            llm.unload_models()
        before = loaded()
        w = Watcher(mine)
        w.start()
        t0 = time.time()
        evaluate.run(system)
        emails = {r["id"]: r for r in data.load("test")}
        preds = [json.loads(x) for x in open(config.RESULTS / f"predictions-{system}.jsonl", encoding="utf-8")]
        with open(config.RESULTS / f"judged-{system}.jsonl", "w", encoding="utf-8", newline="\n") as out:
            for p in preds:
                if p["gold"] in task.NO_REPLY:
                    continue
                score, reason = judge_replies.judge_one(emails[p["id"]], p["reply"])
                out.write(json.dumps({"id": p["id"], "score": score, "reason": reason}, ensure_ascii=False) + "\n")
        w.stop = True
        after = loaded()
        llm.USED_MODELS |= {model, config.JUDGE}
    rec = {"system": system, "model": model, "finished": time.strftime("%Y-%m-%d %H:%M"),
           "minutes": round((time.time() - t0) / 60, 1), "loaded_before": before, "loaded_after": after,
           "watch_samples": w.samples, "foreign_models_seen": sorted(w.foreign), "clean": not w.foreign}
    checks = json.loads(CHECKS.read_text(encoding="utf-8")) if CHECKS.exists() else {}
    checks[system] = rec
    CHECKS.write_text(json.dumps(checks, indent=2), encoding="utf-8", newline="\n")
    print(json.dumps(rec, indent=2))


if __name__ == "__main__":
    main(sys.argv[1])
