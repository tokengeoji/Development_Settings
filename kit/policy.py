"""Capacity gates precede scoring, including for the coordinator."""

import json
from collections import Counter
from decimal import Decimal
from decimal import Decimal
import json
from pathlib import Path

from .core import KINDS, now
from .providers import TTL
from .settings import CORE_KINDS, DEPTHS, LEVELS, defaults, supported_depth, validate_quota

ASTRA, SOL, LUNA = ("gpt-6.3-astra", "gpt-6.2-sol", "gpt-6-luna")
CARBON, NEON, HYDROGEN = ("gemini-4-carbon", "gemini-4-neon", "gemini-4-hydrogen")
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


def protects(kind, profile):
    return kind in CORE_KINDS and profile in ("balanced", "quality")


def primary(agent, kind, profile):
    preference = "quality" if protects(kind, profile) else profile
    return POLICY["profiles"][preference]["prefer"].get(agent)


def builtin_order(agent, kind, profile, fit=None):
    models = POLICY["models"].get(agent, {})
    allowed = (ASTRA, SOL, LUNA) if agent == "codex" else (CARBON, NEON, HYDROGEN)
    desired = primary(agent, kind, profile)
    return sorted(
        (name for name in allowed if models.get(name, {}).get(kind)),
        key=lambda name: (name != desired, -(fit or {}).get(name, {}).get(kind, models[name][kind]), name),
    )


def preferred(agent, kind, profile):
    name = next(iter(builtin_order(agent, kind, profile)), None)
    return name, requested(kind, profile) if name else None


def requested(kind, profile):
    preferred = POLICY["tasks"][kind][0]
    if protects(kind, profile):
        return preferred
    if preferred == "max":
        preferred = {"hard": "xhigh", "visual": "medium"}.get(kind, "high")
    if profile in ("quality", "original"):
        return "high" if profile == "original" or preferred != "xhigh" else preferred
    return preferred


def candidates(agent, models, cfg, kind):
    override = cfg.get("approved", {}).get(agent, {}).get(kind)
    builtins = POLICY["models"].get(agent, {})
    _, minimum, label = POLICY["tasks"][kind]
    profile = cfg["profile"]
    desired = primary(agent, kind, profile)
    core = protects(kind, profile) and not override
    floor = "high" if core and DEPTHS.index(minimum) < DEPTHS.index("high") else minimum
    if override:
        allowed = [override[0]]
    elif builtins:
        allowed = builtin_order(agent, kind, profile, cfg.get("fit"))
    else:
        allowed = [
            cfg.get("defaults", {}).get(agent)
            or next((m for m, spec in models.items() if spec["default"]), None)
        ]
    reasons = []
    ready = []
    for rank, name in enumerate(allowed):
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
            supported = [e for e in levels if supported_depth(name, e, floor)]
            effort = min(
                supported, key=lambda e: (abs(DEPTHS.index(e) - DEPTHS.index(effort)), -DEPTHS.index(e)),
                default=None,
            )
        if (
            ((levels or core) and not effort)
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
        ready.append((rank, fit, name, effort, source))
    if not ready:
        return None, None, 0, label, "model approval required" if not reasons else max(reasons)[1]
    rank, fit, name, effort, source = min(ready)
    fallback = reasons[0][1] if rank and reasons else None
    if name == desired and not override:
        source = f"{source} · {'static primary' if core else profile + ' preference'}"
    return name, effort, fit / 100, f"{label} · {source} {fit}/100", fallback


def choose(agent, models, cfg, kind):
    return candidates(agent, models, cfg, kind)[:2]


def pool_of(quota, agent, model):
    keys = list(quota["groups"])
    if agent == "antigravity" and (not keys or any(k.startswith("agy-") for k in keys)):
        if "gemini" in model:
            return "agy-gemini"
        if "gpt" in model or "claude" in model:
            return "agy-other"
        return "agy-unknown"
    return keys[0] if len(keys) == 1 else agent


def measurements(history, agent, kind, model):
    sample = [
        h for h in history if not h.get("workflow_role")
        and h["agent"] == agent and h["kind"] == kind and h.get("model") == model
    ][-30:]

    def efficiency(key, baseline):
        values = [h[key] for h in sample if h.get(key) and h["state"] == "succeeded"]
        return baseline / (baseline + sum(values) / len(values)) if values else 0.5

    return (
        (1 + sum(h["state"] == "succeeded" for h in sample)) / (2 + len(sample)),
        efficiency("tokens", 4000),
        efficiency("seconds", 120),
    )


def fixed_candidate(agent, models, cfg, kind, role_override):
    fixed_agent, model, effort = role_override
    approved = cfg.get("approved", {}).get(agent, {}).get(kind)
    builtin = POLICY["models"].get(agent, {}).get(model, {}).get(kind, 0)
    explicit = approved == [model, effort]
    score = cfg.get("fit", {}).get(model, {}).get(kind, builtin or (100 if explicit else 0))
    spec = models.get(model, {})
    valid = (
        agent == fixed_agent and score > 0 and (builtin or explicit)
        and supported_depth(model, effort, POLICY["tasks"][kind][1])
        and (effort != "max" or (kind == "coordinator" and model == ASTRA))
        and effort in spec.get("efforts", ())
        and (not approved or explicit)
        and kind in spec.get("kinds", KINDS)
    )
    return (model if valid else None, effort, score / 100, "fixed workflow role",
            None if valid else "fixed role unavailable")


def plan(agents, cfg, db, kind, *, only=None, low=False, bound=True, role_override=None,
         explicit_profile=False, native_turn=False, workflow=False, recheck_agent=None):
    quota_policy = validate_quota({**POLICY["quota"], **cfg.get("quota", {})}, complete=True)
    soft, hard = quota_policy["soft_floor"], quota_policy["hard_floor"]
    profile = cfg["profile"]
    core = protects(kind, profile)
    timestamp = now()
    active = list(db.get("active", {}).values())
    reserved = Counter()
    for job in active:
        reserved[job["pool"]] += Decimal(str(job["reserve"]))
    windows = {}
    for info in agents.values():
        quota = info["quota"]
        if 0 <= timestamp - quota["at"] < TTL:
            for pool, wins in quota["groups"].items():
                windows.setdefault(pool, []).extend(wins)
    rows = {}
    for agent, info in agents.items():
        q = info["quota"]
        approval = cfg.get("approved", {}).get(agent, {}).get(kind)
        if role_override:
            name, effort, fit, rationale, fallback = fixed_candidate(agent, info["models"], cfg, kind, role_override)
            requested_model, target = role_override[1:]
        else:
            name, effort, fit, rationale, fallback = candidates(agent, info["models"], cfg, kind)
            requested_model, target = approval or preferred(agent, kind, profile)
            if not approval:
                target = requested(kind, profile)
            requested_model = requested_model or cfg.get("defaults", {}).get(agent)
        pool_model = requested_model if role_override else name or requested_model
        pool = pool_of(q, agent, pool_model or "")
        wins = windows.get(pool, []) if q["groups"].get(pool) else []
        left = min((w[0] for w in wins), default=None)
        effective = None if left is None else float(max(0, Decimal(str(left)) - reserved[pool]))
        reset = min((r for p, r in wins if p == left), default=None)
        reason = None
        opt = () if workflow or native_turn or role_override else cfg.get("consent", {}).get(agent, [])
        if agent in cfg.get("disabled", []):
            reason = "disabled"
        elif only and agent != only:
            reason = "user selection"
        elif not q["login"]:
            reason = "login unverified"
        elif not name:
            reason = fallback or "model approval required"
        elif not bound and agent not in ("codex", "antigravity", "claude") and agent not in cfg.get("adapters", {}):
            reason = "requires Orca"
        elif kind not in cfg.get("capabilities", {}).get(agent, KINDS):
            reason = "unsupported task"
        elif not 0 <= timestamp - q["at"] < TTL or any(r <= timestamp for _, r in wins):
            reason = "stale"
        elif db.get("limits", {}).get(pool, 0) > timestamp:
            reason = "limit error; awaiting refresh"
            reset = db["limits"][pool]
        elif q["billing"] == "metered" and "metered" not in opt:
            reason = "metered"
        elif (q["billing"] == "unknown" or effective is None) and "unknown" not in opt:
            reason = "unverified"
        elif effective is None and reserved[pool]:
            reason = "unknown in flight"
        elif effective == 0:
            reason = "exhausted or reserved"
        elif effective is not None and effective < hard:
            reason = f"below hard floor {hard:g}%"
        parts = [
            (effective if effective is not None else 10) / 100,
            fit,
            *measurements(db.get("history", []), agent, kind, name),
            max(0, 1 - (reset - timestamp) / 86400) if reset else 0.5,
        ]
        score = sum(x * y for x, y in zip(parts, WEIGHTS))
        busy = sum(j["agent"] == agent for j in active)
        rows[agent] = dict(
            pool=pool, remaining=effective, reset=reset, model=name, effort=effort,
            requested_model=requested_model, requested_effort=target,
            explicit_approval=bool(name and approval == [name, effort]),
            primary=bool(name and name == primary(agent, kind, profile)),
            score=round(score / (1 + busy), 5), factors=parts, kind=kind, fit=fit,
            rationale=rationale, fallback=fallback, reason=reason, warning=None, selection=None,
            soft_floor=soft, hard_floor=hard, low_eco="not_applicable", budget=BUDGET[profile],
            reserve=max(1, BUDGET[profile] // 1000), fast=info["models"].get(name, {}).get("fast", False),
        )
    verified = [r["remaining"] for r in rows.values() if not r["reason"] and r["remaining"] is not None]
    normal = any(remaining >= soft for remaining in verified)
    for row in rows.values():
        if row["reason"]:
            continue
        remaining = row["remaining"]
        if remaining is None:
            if verified:
                row["reason"] = "verified quota preferred"
            else:
                row["warning"] = "quota_unknown"
        elif remaining < soft:
            if normal:
                row["reason"] = f"below {soft:g}%"
            else:
                row["warning"] = "low_quota"

    eligible = {a: r for a, r in rows.items() if not r["reason"]}
    if not eligible:
        return None, rows, {}
    credits = round_robin(db, eligible, kind, profile, only=only, role_override=role_override)

    def rank(agent):
        row = eligible[agent]
        remaining = row["remaining"] or 0
        core_key = (not (row["explicit_approval"] or row["primary"]), -row["fit"])
        if not normal:
            return (-remaining, *(core_key if core else (-row["score"],)), agent)
        if core:
            return (*core_key, -remaining, agent)
        return (-credits.get(agent, row["score"]), agent)

    ranked = sorted(eligible, key=rank)
    for index, agent in enumerate(ranked, 1):
        eligible[agent]["rank"] = index
    winner = ranked[0]
    row = rows[winner]
    row["selection"] = (
        "fixed_role" if role_override else "most_remaining" if row["warning"] == "low_quota"
        else "quota_unknown" if row["warning"] else "core_fit" if core else "weighted"
    )
    excluded = [
        a + " · " + r["reason"] for a, r in rows.items()
        if r["reason"] and r["reason"] != "user selection"
    ]
    if not role_override and excluded:
        row["fallback"] = "; ".join(filter(None, [row["fallback"], *excluded]))
    elif row["selection"] == "weighted" and winner != max(eligible, key=lambda a: eligible[a]["score"]):
        row["fallback"] = row["fallback"] or "weighted account rotation"
    chosen = recheck_agent or winner
    candidate = eligible.get(chosen)
    if candidate and candidate["warning"] == "low_quota":
        apply_low_eco(chosen, candidate, agents[chosen], cfg, kind, enabled=quota_policy["low_eco"],
                      blocked=explicit_profile or native_turn or role_override)
        if candidate["low_eco"] == "applied":
            candidate["factors"][1] = candidate["fit"]
            candidate["factors"][2:5] = measurements(db.get("history", []), chosen, kind, candidate["model"])
            score = sum(value * weight for value, weight in zip(candidate["factors"], WEIGHTS))
            busy = sum(job["agent"] == chosen for job in active)
            candidate["score"] = round(score / (1 + busy), 5)
    if credits:
        credits[winner] -= 1
        if profile == "balanced":
            scale = max(abs(value) for value in credits.values()) / len(credits)
            if scale > 1:
                credits = {agent: value / scale for agent, value in credits.items()}
    return winner, rows, credits


def apply_low_eco(agent, row, info, cfg, kind, *, enabled, blocked):
    if not enabled:
        row["low_eco"] = "off"
        return
    if blocked or cfg["profile"] != "balanced" or kind in CORE_KINDS or row["explicit_approval"]:
        return
    row["low_eco"] = "unchanged"
    desired = primary(agent, kind, "eco")
    if not desired or desired == row["model"] or pool_of(info["quota"], agent, desired) != row["pool"]:
        return
    model, effort, fit, rationale, _ = candidates(agent, info["models"], dict(cfg, profile="eco"), kind)
    if model == desired:
        budget = BUDGET["eco"]
        row.update(model=model, effort=effort, fit=fit, rationale=rationale, budget=budget,
                   reserve=max(1, budget // 1000), low_eco="applied", fast=info["models"][model].get("fast", False),
                   requested_model=model, requested_effort=requested(kind, "eco"))


def credit_bucket(rows):
    return json.dumps(sorted((agent, row["pool"]) for agent, row in rows.items()), separators=(",", ":"))


def round_robin(db, eligible, kind, profile, *, only, role_override):
    if (only or role_override or len(eligible) < 2 or any(r["warning"] for r in eligible.values())
            or profile == "quality" and kind in CORE_KINDS):
        return {}
    # Split one pool's weight across its clients.
    totals = Counter()
    peak = Counter()
    for row in eligible.values():
        totals[row["pool"]] += row["score"]
        peak[row["pool"]] = max(peak[row["pool"]], row["score"])
    if profile == "balanced":
        bucket = db.get("shared_credits", {}).get(credit_bucket(eligible), {})
        credits = bucket.get("balances", {})
    else:
        credits = db.get("credits", {}).get(kind, {})
    weights = {a: r["score"] * peak[r["pool"]] / totals[r["pool"]] for a, r in eligible.items()}
    weight = sum(weights.values())
    for agent, row in eligible.items():
        row["share"] = round(weights[agent] / weight, 4)
    return {a: credits.get(a, 0) + v / weight for a, v in weights.items()}


def commit_credits(db, kind, profile, rows, credits):
    if not credits:
        return
    if profile != "balanced":
        db.setdefault("credits", {})[kind] = credits
        return
    key = credit_bucket({agent: rows[agent] for agent in credits})
    buckets = db.setdefault("shared_credits", {})
    buckets[key] = {"balances": credits, "updated": int(now())}
    ordered = sorted((k for k in buckets if k != key), key=lambda k: (-buckets[k]["updated"], k))
    for old in ordered[7:]:
        del buckets[old]
