"""Capacity gates precede scoring, including for the coordinator."""

from collections import Counter
from pathlib import Path

from .core import KINDS, now
from .providers import TTL
from .settings import LEVELS, defaults

ASTRA, SOL, LUNA = ("gpt-6.3-astra", "gpt-6.2-sol", "gpt-6-luna")
NEON, HYDROGEN, CARBON = ("gemini-4-neon", "gemini-4-hydrogen", "gemini-4-carbon")
EFFORT = LEVELS
POLICY = defaults()
BUDGET = {p: v["budget"] for p, v in POLICY["profiles"].items()}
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
    models = POLICY["models"].get(agent, {})
    choices = [m for m in models if models[m].get(kind)]
    name = POLICY["profiles"][profile]["prefer"].get(agent)
    if name not in choices:
        name = max(choices, key=lambda m: models[m][kind], default=None)
    return name, requested(kind, profile) if name else None


def requested(kind, profile):
    preferred = POLICY["tasks"][kind][0]
    if profile in ("quality", "original"):
        return "high" if profile == "original" or preferred != "xhigh" else preferred
    return preferred


def candidates(agent, models, cfg, kind):
    override = cfg.get("approved", {}).get(agent, {}).get(kind)
    builtins = POLICY["models"].get(agent, {})
    _, minimum, label = POLICY["tasks"][kind]
    profile = cfg["profile"]
    desired = POLICY["profiles"][profile]["prefer"].get(agent)
    if override:
        allowed = [override[0]]
    elif builtins:
        approved = (ASTRA, SOL, LUNA) if agent == "codex" else (HYDROGEN, CARBON, NEON)
        allowed = [model for model in builtins if model in approved]
    else:
        allowed = [
            cfg.get("defaults", {}).get(agent)
            or next((m for m, spec in models.items() if spec["default"]), None)
        ]
    reasons = []
    ready = []
    for name in allowed:
        if not name:
            continue
        base = builtins.get(name, {}).get(kind, 0 if builtins and not override else 65)
        custom = cfg.get("fit", {}).get(name, {})
        fit = custom.get(kind, base)
        if not fit or (not base and not override):
            reasons.append((fit, "unsupported task"))
            continue
        spec = models.get(name)
        if not spec:
            reasons.append((fit, "approved model unavailable"))
            continue
        if kind not in spec.get("kinds", KINDS) or (
            kind == "visual"
            and (
                spec.get("vision") is False
                or (not builtins and not override and spec.get("vision") is not True)
            )
        ):
            reasons.append((fit, "capability unavailable"))
            continue
        levels = spec["efforts"]
        effort = override[1] if override else requested(kind, profile)
        if not override:
            supported = [e for e in levels if e in EFFORT and EFFORT.index(e) >= EFFORT.index(minimum)]
            effort = min(
                supported, key=lambda e: abs(EFFORT.index(e) - EFFORT.index(effort)), default=None
            )
        if (
            (levels and not effort)
            or (effort and effort not in levels)
            or (effort in EFFORT and EFFORT.index(effort) < EFFORT.index(minimum))
            or (
                not effort
                and (
                    spec.get("normal") in ("ultra", "max", "persistent")
                    or (
                        spec.get("normal") in EFFORT
                        and EFFORT.index(spec["normal"]) < EFFORT.index(minimum)
                    )
                )
            )
        ):
            reasons.append((fit, "required effort unavailable"))
            continue
        source = "explicit approval" if override else "local fit" if kind in custom else "estimated fit"
        ready.append((desired == name, fit, name, effort, source))
    if not ready:
        return None, None, 0, label, "model approval required" if not reasons else max(reasons)[1]
    bias, fit, name, effort, source = max(ready)
    fallback = next((reason for score, reason in sorted(reasons, reverse=True) if score > fit), None)
    if bias:
        source = profile + " preference"
    return name, effort, fit / 100, f"{label} · {source} {fit}/100", fallback


def choose(agent, models, cfg, kind):
    return candidates(agent, models, cfg, kind)[:2]


def pool_of(quota, agent, model):
    keys = list(quota["groups"])
    if agent == "antigravity" and any(k.startswith("agy-") for k in keys):
        if "gemini" in model:
            return "agy-gemini"
        if "gpt" in model or "claude" in model:
            return "agy-other"
        return "agy-unknown"
    return keys[0] if len(keys) == 1 else agent


def measurements(history, agent, kind, model):
    sample = [
        h for h in history if h["agent"] == agent and h["kind"] == kind and h.get("model") == model
    ][-30:]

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
        name, effort, fit, rationale, fallback = candidates(agent, info["models"], cfg, kind)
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
            reason = fallback or "model approval required"
        elif (
            not bound
            and agent not in ("codex", "antigravity", "claude")
            and agent not in cfg.get("adapters", {})
        ):
            reason = "requires Orca"
        elif kind not in cfg.get("capabilities", {}).get(agent, KINDS):
            reason = "unsupported task"
        metrics = measurements(db.get("history", []), agent, kind, name)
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
            kind=kind,
            fit=fit,
            rationale=rationale,
            fallback=fallback,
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
    excluded = [
        a + " · " + r["reason"]
        for a, r in rows.items()
        if r["reason"] and r["reason"] != "user selection"
    ]
    if excluded:
        rows[winner]["fallback"] = "; ".join(filter(None, [rows[winner]["fallback"], *excluded]))
    elif winner != max(eligible, key=lambda a: eligible[a]["score"]):
        rows[winner]["fallback"] = "weighted account rotation"
    credits[winner] -= 1
    return winner, rows, credits
