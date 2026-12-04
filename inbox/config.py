"""Settings, read from environment variables (see .env.example). Nothing secret lives here."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
RESULTS = ROOT / "results"
RUNTIME = Path(os.environ.get("ASSISTANT_STATE_DIR", ROOT / ".assistant"))   # audit log, alerts, kill switch

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")

# The small model (runs on an ordinary office PC) and its Hugging Face twin for the fine-tune.
STUDENT = os.environ.get("STUDENT_MODEL", "qwen2.5:1.5b")
STUDENT_HF = os.environ.get("STUDENT_HF_MODEL", "Qwen/Qwen2.5-1.5B-Instruct")
LORA_MODEL = os.environ.get("LORA_MODEL", "inbox-assistant-lora")

# A bigger local model: writes the sample data and the replies the fine-tune learns from, and is the
# "larger local model" row.
TEACHER = os.environ.get("TEACHER_MODEL", "qwen3:14b")
# The judge comes from a different model family than every model it grades.
JUDGE = os.environ.get("JUDGE_MODEL", "gemma4:12b")

# The cloud row. Only runs with a key in .env and CLOUD_OK=1 (Rhine's OK to spend), see scripts/evaluate.py.
CLOUD_MODEL = os.environ.get("CLOUD_MODEL", "")
CLOUD_BUDGET_USD = float(os.environ.get("CLOUD_BUDGET_USD", "10"))

# Which model the running assistant uses.
ASSISTANT_MODEL = os.environ.get("ASSISTANT_MODEL", LORA_MODEL)

SEED = int(os.environ.get("SEED", "11"))


def load_dotenv():
    """Read KEY=value lines from .env (never committed) into the environment, without overriding."""
    p = ROOT / ".env"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            k, sep, v = line.partition("=")
            if sep and k.strip() and not k.strip().startswith("#"):
                os.environ.setdefault(k.strip(), v.strip())
