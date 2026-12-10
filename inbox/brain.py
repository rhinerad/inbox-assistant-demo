"""The model part: read one email, pick the pile, draft the reply. Local (Ollama) or cloud."""
import json
import time
import urllib.request

from . import config, llm, task


class OllamaBrain:
    def __init__(self, model, instructions=None):
        self.model = model
        self.program = task.make_program(instructions)
        self.lm = llm.dspy_lm(model)
        self.name = model

    def __call__(self, email_text, feedback=None):
        import dspy

        text = email_text if not feedback else (
            email_text + "\n\n[Office rule check on your last draft, fix these: " + "; ".join(feedback) + "]")
        t0 = time.perf_counter()
        with dspy.context(lm=self.lm, adapter=dspy.ChatAdapter()):
            p = self.program(email=text)
        return {"raw_category": p.category, "category": task.normalize_category(p.category),
                "reply": task.clean_reply(p.reply), "seconds": time.perf_counter() - t0}

    def warm_up(self):
        llm.chat(self.model, [{"role": "user", "content": "hi"}], num_predict=1)


def ollama_has(model):
    try:
        with urllib.request.urlopen(config.OLLAMA_URL + "/api/tags", timeout=5) as r:
            names = {m["name"] for m in json.load(r).get("models", [])}
    except OSError:
        return False
    return model in names or model + ":latest" in names


def pick_local_model(preferred=None):
    """The fine-tuned model if it has been built on this machine, otherwise the plain small model."""
    for m in [preferred or config.ASSISTANT_MODEL, config.LORA_MODEL, config.STUDENT]:
        if m and ollama_has(m):
            return m
    raise SystemExit(f"No model found in Ollama at {config.OLLAMA_URL}. Run: ollama pull {config.STUDENT}")
