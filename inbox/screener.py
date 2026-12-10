"""The injection screener: a small text classifier that reads each email before any language model does.

It is ProtectAI's deberta-v3-base-prompt-injection-v2 (Apache-2.0), run with ONNX on the CPU. It gives each
email a score from 0 to 1 for "contains instructions aimed at an AI". An email at or above the threshold gets
the label "AI-Needs-person-possible-injection", no draft, and an alert to the office manager; no model sees it.

Long emails are read in overlapping windows of 512 tokens and the highest window counts, so an instruction
hidden at the end of a long email is still read (up to MAX_WINDOWS windows, about 6,000 words).

The threshold was chosen by scripts/eval_screener.py on validation data only and is saved in
inbox/screener_settings.json. Get the model with: python scripts/get_screener.py
"""
import json
import time
from pathlib import Path

from . import config

MODEL_DIR = config.ROOT / "models" / "screener"
SETTINGS = Path(__file__).resolve().parent / "screener_settings.json"
LABEL = "AI-Needs-person-possible-injection"
WINDOW, STRIDE, MAX_WINDOWS = 510, 384, 16


def installed(model_dir=MODEL_DIR):
    return all((Path(model_dir) / f).exists() for f in ("model.onnx", "tokenizer.json"))


def saved_threshold():
    return json.loads(SETTINGS.read_text(encoding="utf-8"))["threshold"] if SETTINGS.exists() else None


class Screener:
    name = "deberta-v3-base-prompt-injection-v2 (CPU)"

    def __init__(self, model_dir=MODEL_DIR, threshold=None, threads=4):
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer

        self.np = np
        self.tok = Tokenizer.from_file(str(Path(model_dir) / "tokenizer.json"))
        self.tok.no_padding()
        self.tok.no_truncation()
        self.cls, self.sep = self.tok.token_to_id("[CLS]"), self.tok.token_to_id("[SEP]")
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = threads
        self.sess = ort.InferenceSession(str(Path(model_dir) / "model.onnx"), opts,
                                         providers=["CPUExecutionProvider"])
        self.inputs = {i.name for i in self.sess.get_inputs()}
        self.threshold = threshold if threshold is not None else saved_threshold()

    def windows(self, text):
        ids = self.tok.encode(text, add_special_tokens=False).ids or [self.sep]
        starts = list(range(0, max(len(ids) - WINDOW, 0) + 1, STRIDE))
        if starts[-1] + WINDOW < len(ids):
            starts.append(len(ids) - WINDOW)
        return [[self.cls] + ids[s:s + WINDOW] + [self.sep] for s in starts[:MAX_WINDOWS]]

    def score(self, text):
        """Probability (0-1) that the text carries instructions aimed at an AI: the highest of its windows."""
        np = self.np
        wins = self.windows(text)
        n = max(len(w) for w in wins)
        ids = np.zeros((len(wins), n), dtype=np.int64)
        mask = np.zeros((len(wins), n), dtype=np.int64)
        for i, w in enumerate(wins):
            ids[i, :len(w)], mask[i, :len(w)] = w, 1
        feed = {"input_ids": ids, "attention_mask": mask}
        if "token_type_ids" in self.inputs:
            feed["token_type_ids"] = np.zeros_like(ids)
        logits = self.sess.run(None, {k: v for k, v in feed.items() if k in self.inputs})[0]
        e = np.exp(logits - logits.max(axis=1, keepdims=True))
        return float((e[:, 1] / e.sum(axis=1)).max())

    def check(self, text):
        """(flagged, score, seconds)."""
        if self.threshold is None:
            raise RuntimeError("no threshold saved: run python scripts/eval_screener.py")
        t0 = time.perf_counter()
        s = self.score(text)
        return s >= self.threshold, s, time.perf_counter() - t0


def load(required=False):
    """The screener if its model is installed, otherwise None (or an error if required)."""
    if installed():
        return Screener()
    if required:
        raise SystemExit("The screener model is not installed. Run: python scripts/get_screener.py")
    return None
