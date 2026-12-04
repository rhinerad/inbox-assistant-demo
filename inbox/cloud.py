"""The cloud row: the same instructions and answer format, run on a cloud model, with token and cost logging.

Two ways to reach the model (CLOUD_BACKEND):
  claude-code  (default) through the Claude Code command line (`claude -p`), on the owner's Claude
               subscription. This is how the published cloud row was run. Claude Code adds some context of
               its own to each call (about 1,400 tokens); it is counted in the token totals.
  api          straight to the Anthropic API with ANTHROPIC_API_KEY.
Either way it runs only with CLOUD_OK=1 (the owner's go-ahead), and stops at CLOUD_BUDGET_USD (default $10).

Cost per 1,000 emails is computed from the measured token counts at the vendor's list price, counting every
input token at the full input price (no caching discount), so it is if anything a little high. Prices were
read from https://platform.claude.com/docs/en/about-claude/pricing on 2026-12-04.
"""
import json
import os
import shutil
import subprocess
import tempfile
import time

from . import config, task

PRICES_USD_PER_MTOK = {            # model id: (input, output), standard (non-batch) prices
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
}
PRICE_SOURCE = "https://platform.claude.com/docs/en/about-claude/pricing (read 2026-12-04)"


class BudgetExceeded(RuntimeError):
    pass


class CloudBrain:
    def __init__(self, model=None, budget=None, backend=None):
        import dspy

        self.model = model or config.CLOUD_MODEL or "claude-haiku-5-5"
        if self.model not in PRICES_USD_PER_MTOK:
            raise SystemExit(f"no price on file for {self.model}; add it to PRICES_USD_PER_MTOK from the vendor page")
        self.backend = backend or os.environ.get("CLOUD_BACKEND", "claude-code")
        self.name = self.model
        self.budget = budget if budget is not None else config.CLOUD_BUDGET_USD
        self.program = task.make_program()
        self.adapter = dspy.ChatAdapter()
        self.tokens_in = self.tokens_out = self.calls = 0
        self.reported_usd = 0.0
        if self.backend == "api":
            self.lm = dspy.LM("anthropic/" + self.model, temperature=0.0, max_tokens=700, cache=False)
        else:
            self.claude = shutil.which("claude") or "claude"
            self.cwd = tempfile.mkdtemp(prefix="inbox-cloud-")   # an empty folder: no project files picked up

    @property
    def cost(self):
        pin, pout = PRICES_USD_PER_MTOK[self.model]
        return (self.tokens_in * pin + self.tokens_out * pout) / 1e6

    def _claude_code(self, messages):
        system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
        user = "\n\n".join(m["content"] for m in messages if m["role"] != "system")
        sp = os.path.join(self.cwd, "system.txt")          # a file: multi-line arguments don't survive claude.cmd
        with open(sp, "w", encoding="utf-8") as f:
            f.write(system)
        cmd = [self.claude, "-p", "--model", self.model, "--system-prompt-file", sp, "--tools", "",
               "--strict-mcp-config", "--no-session-persistence", "--setting-sources", "", "--output-format", "json"]
        for attempt in range(3):
            p = subprocess.run(cmd, input=user, capture_output=True, text=True, encoding="utf-8", cwd=self.cwd,
                               timeout=300)
            try:
                out = json.loads(p.stdout)
                if not out.get("is_error"):
                    break
            except ValueError:
                out = None
            time.sleep(5 * (attempt + 1))
        if not out:
            raise RuntimeError(f"claude -p failed: {(p.stderr or p.stdout)[:300]}")
        u = out.get("usage") or {}
        tin = u.get("input_tokens", 0) + u.get("cache_creation_input_tokens", 0) + u.get("cache_read_input_tokens", 0)
        self.reported_usd += out.get("total_cost_usd") or 0
        return out.get("result") or "", tin, u.get("output_tokens", 0)

    def __call__(self, email_text):
        import dspy

        if self.cost >= self.budget:
            raise BudgetExceeded(f"cloud budget ${self.budget} reached")
        t0 = time.perf_counter()
        sig = self.program.signature
        if self.backend == "api":
            n = len(self.lm.history)
            with dspy.context(lm=self.lm, adapter=self.adapter):
                p = self.program(email=email_text)
            cat, reply = p.category, p.reply
            tin = sum((h.get("usage") or {}).get("prompt_tokens", 0) for h in self.lm.history[n:])
            tout = sum((h.get("usage") or {}).get("completion_tokens", 0) for h in self.lm.history[n:])
        else:
            msgs = self.adapter.format(sig, demos=[], inputs={"email": email_text})
            text, tin, tout = self._claude_code(msgs)
            parsed = self.adapter.parse(sig, text)        # raises on an unreadable answer, like the local runs
            cat, reply = parsed.get("category"), parsed.get("reply")
        secs = time.perf_counter() - t0
        self.tokens_in += tin
        self.tokens_out += tout
        self.calls += 1
        return {"raw_category": cat, "category": task.normalize_category(cat), "reply": task.clean_reply(reply),
                "seconds": secs, "tokens_in": tin, "tokens_out": tout}

    def save_cost(self, path):
        pin, pout = PRICES_USD_PER_MTOK[self.model]
        rec = {"model": self.model, "route": "Claude Code (claude -p) on a Claude subscription"
               if self.backend != "api" else "Anthropic API", "calls": self.calls,
               "tokens_in": self.tokens_in, "tokens_out": self.tokens_out,
               "usd_at_list_price": round(self.cost, 4),
               "usd_per_1000_emails": round(1000 * self.cost / max(self.calls, 1), 3),
               "claude_code_reported_usd": round(self.reported_usd, 4) if self.backend != "api" else None,
               "price_in_per_mtok": pin, "price_out_per_mtok": pout, "price_source": PRICE_SOURCE,
               "note": "Every input token counted at the full list input price (no caching discount)."}
        path.write_text(json.dumps(rec, indent=2), encoding="utf-8", newline="\n")
        return rec
