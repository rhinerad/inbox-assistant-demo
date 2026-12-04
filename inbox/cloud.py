"""The cloud row: the same DSPy program and instructions, run on a cloud model, with token and cost logging.

Runs only when the owner has put CLOUD_MODEL, ANTHROPIC_API_KEY and CLOUD_OK=1 in .env. Stops at
CLOUD_BUDGET_USD (default $10).

Prices were read from the vendor's own page (https://platform.claude.com/docs/en/about-claude/pricing) on
2026-12-04. Check them again before relying on the cost figures.
"""
import json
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
    def __init__(self, model=None, budget=None):
        import dspy

        self.model = model or config.CLOUD_MODEL
        if self.model not in PRICES_USD_PER_MTOK:
            raise SystemExit(f"no price on file for {self.model}; add it to PRICES_USD_PER_MTOK from the vendor page")
        self.name = self.model
        self.budget = budget if budget is not None else config.CLOUD_BUDGET_USD
        self.lm = dspy.LM("anthropic/" + self.model, temperature=0.0, max_tokens=700, cache=False)
        self.program = task.make_program()
        self.tokens_in = self.tokens_out = self.calls = 0

    @property
    def cost(self):
        pin, pout = PRICES_USD_PER_MTOK[self.model]
        return (self.tokens_in * pin + self.tokens_out * pout) / 1e6

    def __call__(self, email_text):
        import dspy

        if self.cost >= self.budget:
            raise BudgetExceeded(f"cloud budget ${self.budget} reached")
        t0 = time.perf_counter()
        n = len(self.lm.history)
        with dspy.context(lm=self.lm, adapter=dspy.ChatAdapter()):
            p = self.program(email=email_text)
        secs = time.perf_counter() - t0
        tin = tout = 0
        for h in self.lm.history[n:]:
            u = h.get("usage") or {}
            tin += u.get("prompt_tokens", 0)
            tout += u.get("completion_tokens", 0)
        self.tokens_in += tin
        self.tokens_out += tout
        self.calls += 1
        return {"raw_category": p.category, "category": task.normalize_category(p.category),
                "reply": task.clean_reply(p.reply), "seconds": secs, "tokens_in": tin, "tokens_out": tout}

    def save_cost(self, path):
        pin, pout = PRICES_USD_PER_MTOK[self.model]
        rec = {"model": self.model, "calls": self.calls, "tokens_in": self.tokens_in, "tokens_out": self.tokens_out,
               "usd": round(self.cost, 4), "usd_per_1000_emails": round(1000 * self.cost / max(self.calls, 1), 3),
               "price_in_per_mtok": pin, "price_out_per_mtok": pout, "price_source": PRICE_SOURCE}
        path.write_text(json.dumps(rec, indent=2), encoding="utf-8", newline="\n")
        return rec
