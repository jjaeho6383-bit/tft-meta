"""analysis/config.json 로더 (확정 규칙)."""
import json
import os

PATH = os.path.join(os.path.dirname(__file__), "config.json")


def load(path=PATH):
    with open(path, encoding="utf-8") as f:
        c = json.load(f)
    c["tier_cuts"] = [tuple(x) for x in c["tier_cuts"]]
    return c


CFG = load()
