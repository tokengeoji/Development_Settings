"""Capacity gates precede scoring, including for the coordinator."""

from collections import Counter
from pathlib import Path

from .core import KINDS, now
from .providers import TTL

ASTRA, SOL, LUNA = ("gpt-6.3-astra", "gpt-6.2-sol", "gpt-6-luna")
NEON, HYDROGEN, CARBON = ("gemini-4-neon", "gemini-4-hydrogen", "gemini-4-carbon")
EFFORT = ("none", "minimal", "low", "medium", "high", "xhigh")
BUDGET = dict(eco=1800, balanced=4000, fast=2400, quality=8000, original=4000)
WEIGHTS = (0.40, 0.25, 0.15, 0.10, 0.05, 0.05)


def stack():
    return sorted(
        {
            label
            for label, file in (
                ("python", "pyproject.toml"),
                ("node", "package.json"),
                ("rust", "Cargo.toml"),
                ("go", "go.mod"),
                ("cmake", "CMakeLists.txt"),
                ("python", "requirements.txt"),
            )
            if Path(file).is_file()
        }
    )


def preferred(agent, kind, profile):
    if agent == "codex":
        if profile == "original":
            return SOL, "high"
        if profile == "quality" or kind in ("coordinator", "design", "hard"):
            return ASTRA, "xhigh" if kind == "hard" else "high"
        if kind == "trivial" or profile in ("fast", "eco") and kind != "debug":
            return LUNA, "medium"
        return SOL, "high" if kind == "debug" else "medium"
    if agent == "antigravity":
        if profile in ("quality", "original"):
            return NEON, "high"
        if kind == "docs":
            return CARBON, "low"
        if kind == "search" or profile in ("eco", "fast"):
            return HYDROGEN, "low"
        return NEON, "medium"
    return None, None


def choose(agent, models, cfg, kind):
    override = cfg.get("approved", {}).get(agent, {}).get(kind)
    name, effort = override or preferred(agent, kind, cfg["profile"])
    if not name:
        name = cfg.get("defaults", {}).get(agent)
        if not name:
            name = next((m for m, spec in models.items() if spec["default"]), None)
    spec = models.get(name)
    if not spec:
        return None, None
    levels = spec["efforts"]
    if not override and effort not in levels:
        target = EFFORT.index(effort) if effort else EFFORT.index("medium")
        effort = min(
            (e for e in levels if e in EFFORT), key=lambda e: abs(EFFORT.index(e) - target), default=None
        )
    if (
        (levels and not effort)
        or (effort and effort not in levels)
        or (not override and not effort and spec.get("normal") in ("ultra", "max", "persistent"))
    ):
        return None, None
    return name, effort


def pool_of(quota, agent, model):
    keys = list(quota["groups"])
    if agent == "antigravity" and any(k.startswith("agy-") for k in keys):
        if "gemini" in model:
            return "agy-gemini"
        if "gpt" in model or "claude" in model:
            return "agy-other"
        return "agy-unknown"
    return keys[0] if len(keys) == 1 else agent


def measurements(history, agent, kind):
    sample = [h for h in history if h["agent"] == agent and h["kind"] == kind][-30:]

    def efficiency(key, baseline):
        values = [h[key] for h in sample if h.get(key) and h["state"] == "succeeded"]
        return baseline / (baseline + sum(values) / len(values)) if values else 0.5

    return (
        (1 + sum(h["state"] == "succeeded" for h in sample)) / (2 + len(sample)),
        efficiency("tokens", 4000),
        efficiency("seconds", 120),
    )


def plan(agents, cfg, db, kind, *, only=None, low=False, bound=True):
    active = list(db.get("active", {}).values())
    reserved = Counter()
    for job in active:
        reserved[job["pool"]] += job["reserve"]
    windows = {}
    for info in agents.values():
        quota = info["quota"]
        if 0 <= now() - quota["at"] < TTL:
            for pool, wins in quota["groups"].items():
                windows.setdefault(pool, []).extend(wins)
    rows = {}
    for agent, info in agents.items():
        q = info["quota"]
        name, effort = choose(agent, info["models"], cfg, kind)
        pool = pool_of(q, agent, name or "")
        wins = windows.get(pool, [])
        left = min((w[0] for w in wins), default=None)
        effective = None if left is None else max(0, left - reserved[pool])
        reset = min((r for p, r in wins if p == left), default=None)
        reason = None
        opt = cfg.get("consent", {}).get(agent, [])
        if agent in cfg.get("disabled", []):
            reason = "disabled"
        elif only and agent != only:
            reason = "user selection"
        elif not q["login"]:
            reason = "login unverified"
        elif not 0 <= now() - q["at"] < TTL or any(r <= now() for _, r in wins):
            reason = "stale"
        elif db.get("limits", {}).get(pool, 0) > now():
            reason = "limit error; awaiting refresh"
            reset = db["limits"][pool]
        elif effective == 0:
            reason = "exhausted or reserved"
        elif (
            effective is not None
            and effective < 20
            and not (low and only == agent and not reserved[pool])
        ):
            reason = "below 20%"
        elif q["billing"] == "metered" and "metered" not in opt:
            reason = "metered"
        elif (q["billing"] == "unknown" or not q["groups"].get(pool)) and "unknown" not in opt:
            reason = "unverified"
        elif effective is None and reserved[pool]:
            reason = "unknown in flight"
        elif not name:
            reason = "model approval required"
        elif (
            not bound
            and agent not in ("codex", "antigravity", "claude")
            and agent not in cfg.get("adapters", {})
        ):
            reason = "requires Orca"
        elif kind not in cfg.get("capabilities", {}).get(agent, KINDS):
            reason = "unsupported task"
        best = "antigravity" if kind in ("docs", "test", "search") else "codex"
        fit = 1 if agent == best else 0.55
        metrics = measurements(db.get("history", []), agent, kind)
        parts = [
            (effective if effective is not None else 10) / 100,
            fit,
            *metrics,
            max(0, 1 - (reset - now()) / 86400) if reset else 0.5,
        ]
        score = sum(x * y for x, y in zip(parts, WEIGHTS))
        busy = sum(j["agent"] == agent for j in active)
        rows[agent] = dict(
            pool=pool,
            remaining=effective,
            reset=reset,
            model=name,
            effort=effort,
            score=round(score / (1 + busy), 5),
            factors=parts,
            reason=reason,
        )
    eligible = {a: r for a, r in rows.items() if not r["reason"]}
    if not eligible:
        return None, rows, {}
    # Smooth weighted round robin. Split one pool's weight across its clients.
    totals = Counter()
    peak = Counter()
    for r in eligible.values():
        totals[r["pool"]] += r["score"]
        peak[r["pool"]] = max(peak[r["pool"]], r["score"])
    credits = db.get("credits", {}).get(kind, {})
    weights = {a: r["score"] * peak[r["pool"]] / totals[r["pool"]] for a, r in eligible.items()}
    credits = {a: credits.get(a, 0) + v / sum(weights.values()) for a, v in weights.items()}
    winner = max(credits, key=credits.get)
    for agent, row in eligible.items():
        row["share"] = round(weights[agent] / sum(weights.values()), 4)
    credits[winner] -= 1
    return winner, rows, credits
