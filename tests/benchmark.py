"""Replay a 24-task routing workload or compare paired measurements on stdin."""

import json
import math
import sys
from collections import Counter

from kit.core import now
from kit.policy import ASTRA, CARBON, HYDROGEN, LUNA, NEON, SOL, commit_credits, plan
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
    for agent, names in (("codex", (ASTRA, SOL, LUNA)), ("antigravity", (CARBON, NEON, HYDROGEN))):
        pool = "codex" if agent == "codex" else "agy-gemini"
        agents[agent] = dict(
            models={
                name: dict(
                    efforts=["low", "medium", "high"]
                    if name == CARBON
                    else ["low", "medium", "high", "xhigh"]
                )
                for name in names
            },
            quota=capacity("subscription", {pool: [[85, now() + 18000]]}, True),
        )
    db = {"credits": {}}
    distribution = Counter()
    for kind in TASKS:
        winner, rows, credits = plan(agents, {"profile": "balanced"}, db, kind)
        if not winner:
            raise ValueError("unexpected pause")
        commit_credits(db, kind, "balanced", rows, credits)
        distribution[winner] += 1
    return dict(simulated=len(TASKS), distribution=distribution, savings=None)


def workflow_replay():
    from test_workflow import WorkflowCLI

    results = []
    for rejected in (0, 2):
        case = WorkflowCLI()
        case.setUp()
        try:
            case.env["REJECT"] = str(rejected)
            result = case.start("--agent", "codex")
            calls = case.calls("planner", "plan_reviewer", "worker", "deliverable_reviewer")
            assert result["state"] == "completed"
            assert len(calls) == 4 + 2 * rejected and calls.count("worker") == 1
            results.append(dict(rounds=result["round"], calls=dict(Counter(calls)),
                                duplicate_execution=calls.count("worker") - 1))
        finally:
            case.doCleanups()
    return dict(simulated=results)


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
    if "--compare" in sys.argv:
        output = compare(json.load(sys.stdin))
    elif "--workflow" in sys.argv:
        output = workflow_replay()
    else:
        output = replay()
    print(json.dumps(output))
