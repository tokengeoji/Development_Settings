"""Replay a 24-task routing workload or compare paired measurements on stdin."""

import json
import math
import sys
from collections import Counter

from kit.core import now
from kit.policy import ASTRA, CARBON, HYDROGEN, LUNA, NEON, SOL, plan
from kit.providers import capacity

TASKS = (
    "coordinator",
    "design",
    "hard",
    "debug",
    "code",
    "docs",
    "test",
    "search",
    "trivial",
    "test",
    "code",
    "docs",
) * 2


def replay():
    agents = {}
    for agent, names in (("codex", (ASTRA, SOL, LUNA)), ("antigravity", (NEON, HYDROGEN, CARBON))):
        pool = "codex" if agent == "codex" else "agy-gemini"
        agents[agent] = dict(
            models={name: dict(efforts=["low", "medium", "high", "xhigh"]) for name in names},
            quota=capacity("subscription", {pool: [[85, now() + 18000]]}, True),
        )
    db = {"credits": {}}
    distribution = Counter()
    for kind in TASKS:
        winner, rows, db["credits"][kind] = plan(agents, {"profile": "balanced"}, db, kind)
        if not winner:
            raise ValueError("unexpected pause")
        distribution[winner] += 1
    return dict(simulated=len(TASKS), distribution=distribution, savings=None)


def compare(records):
    if len(records) < 20:
        raise ValueError("need 20 paired tasks")
    output = {}
    for metric, target in (("tokens", 0.3), ("seconds", 0.2)):

        def total(run):
            values = [row[run][metric] for row in records]
            if not all(type(x) in (float, int) and math.isfinite(x) and x > 0 for x in values):
                raise ValueError("invalid measurement")
            return sum(values)

        saving = 1 - total("routed") / total("baseline")
        output[metric] = dict(reduction=round(saving, 4), target=target, reached=saving >= target)
    return output


if __name__ == "__main__":
    print(json.dumps(compare(json.load(sys.stdin)) if "--compare" in sys.argv else replay()))
