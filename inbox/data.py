"""Load the SAMPLE DATA splits."""
import json

from . import config


def load(split):
    rows = []
    with open(config.DATA / f"{split}.jsonl", encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            if "_note" not in r:
                rows.append(r)
    return rows
