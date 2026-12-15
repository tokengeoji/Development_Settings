"""Only aggregates and public policy labels reach the localhost dashboard."""

import os
import platform
import shutil
from collections import Counter
from pathlib import Path

from .core import STATE, now, read, write
from .manage import BACKUPS, drift
from .policy import POLICY, plan
from .providers import TTL
from .settings import CORE_KINDS


def devices():
    shm = Path("/dev/shm")
    return dict(
        wsl="microsoft" in platform.release().lower(),
        cpus=os.cpu_count(),
        shmMiB=shutil.disk_usage(shm).total // 1048576 if shm.exists() else None,
        gpuBridge=Path("/dev/dxg").exists(),
        cudaTool=bool(shutil.which("nvidia-smi")),
        usbTool=bool(shutil.which("lsusb")),
        serial=sum(len(list(Path("/dev").glob(p))) for p in ("ttyUSB*", "ttyACM*")),
    )


def stats(db):
    fixed = [j for j in db["history"] if j.get("workflow_role")]
    h = [j for j in db["history"] if not j.get("workflow_role")]
    tokens = [j["tokens"] for j in h if j["tokens"] is not None]
    return dict(
        workflow=dict(calls=len(fixed), tokens=sum(j["tokens"] or 0 for j in fixed)),
        distribution=dict(Counter(j["agent"] for j in h)),
        by_model=dict(Counter(f"{j['kind']} · {j['model']} · {j['state']}" for j in h)),
        outcomes=dict(Counter(j["state"] for j in h)),
        measured=len(tokens),
        tokens=sum(tokens) if tokens else None,
        seconds=sum(j["seconds"] for j in h) if h else None,
        overBudget=sum((j["tokens"] or 0) > j["budget"] for j in h),
    )


def recommendations(db):
    recs = []
    history = [j for j in db["history"] if not j.get("workflow_role")]
    for kind in sorted({j["kind"] for j in history}):
        runs = [j for j in history if j["kind"] == kind and j["tokens"] is not None]
        if len(runs) >= 5 and sum(j["tokens"] > j["budget"] for j in runs) > len(runs) / 2:
            action = "shorten context while preserving the core model" if kind in CORE_KINDS else "try eco and shorten context"
            recs.append(f"{kind} · {action}")
        if len(runs) >= 5 and sum(j["state"] == "failed" for j in runs) >= 3:
            recs.append(kind + " · review failures before choosing quality")
        candidates = {}
        for j in history:
            if j["kind"] == kind:
                candidates.setdefault(j["model"], []).append(j["state"] == "succeeded")
        rates = {m: sum(values) / len(values) for m, values in candidates.items() if len(values) >= 5}
        if len(rates) > 1 and max(rates.values()) - min(rates.values()) >= 0.2:
            recs.append(
                f"{kind} · review {max(rates, key=rates.get)} · observed success · approval required"
            )
    return recs


def quota_cache(cfg, db):
    agents = read(STATE / "cache.json", {})
    _, rows, _ = plan(agents, cfg, db, "coordinator")
    return {
        agent: dict(at=agents[agent]["quota"]["at"], pool=row["pool"],
                    remaining=None if row["reason"] == "stale" else row["remaining"],
                    reason=row["reason"], warning=row["warning"])
        for agent, row in rows.items()
    }


def percentage(value):
    return "unknown" if value is None else f"{value}%".replace(".0%", "%")


def quota_warning(record):
    if record.get("warning") == "low_quota":
        return (f"low_quota {percentage(record['remaining'])} · "
                f"hard {record['hard_floor']:g}% / soft {record['soft_floor']:g}%")
    return record.get("warning") or ""


def dashboard(cfg, db):
    agents = read(STATE / "cache.json", {})
    winner, rows, _ = plan(agents, cfg, db, "coordinator")
    metrics = stats(db)

    def fmt(obj):
        return " · ".join(f"{k} {v}" for k, v in obj.items()) or "—"

    quota = cfg.get("quota", POLICY["quota"])
    chosen = rows.get(winner, {})
    prediction = " · ".join(filter(None, (
        "predicted", winner, chosen.get("selection"), quota_warning(chosen),
    ))) if winner else "paused / unknown"
    sections = {
        "Coordinator": [prediction, cfg["profile"]],
        "Agents · % · reset UTC": [],
        "Quota pools": [f"soft {quota['soft_floor']:g}% · hard {quota['hard_floor']:g}%"],
        "Routing": [],
        "Recent outcomes": [" · ".join(filter(None, (j["kind"], j["model"], j["state"], quota_warning(j))))
                            for j in db["history"][-5:]],
        "Tasks": [fmt(metrics["distribution"]), fmt(metrics["outcomes"])],
        "Usage": [
            f"{metrics['tokens'] if metrics['tokens'] is not None else 'unknown'} tokens · {metrics['measured']} samples",
            f"{metrics['seconds'] if metrics['seconds'] is not None else 'unknown'} s",
        ],
        "Recommendations": recommendations(db),
        "Extensions": cfg["extensions"],
        "Devices": [fmt(devices())],
        "Recovery": [
            f"{len(db['pending'])} paused · {len(list(BACKUPS.glob('*')))} backups · {len(drift())} changed"
        ],
    }
    import datetime

    seen = set()
    for agent, info in agents.items():
        for pool, wins in info["quota"]["groups"].items():
            if pool in seen or not wins:
                continue
            seen.add(pool)
            observed = info["quota"]["at"]
            fresh = 0 <= now() - observed < TTL and all(r > now() for _, r in wins)
            value = percentage(min(w[0] for w in wins)) if fresh else "unknown"
            sections["Quota pools"].append(f"{pool} · {value} · {len(wins)} windows")
    for agent, r in rows.items():
        reset = (
            datetime.datetime.fromtimestamp(r["reset"], datetime.timezone.utc).strftime("%m-%d %H:%M")
            if r["reset"]
            else "?"
        )
        pct = percentage(r["remaining"])
        status = r["reason"] or quota_warning(r) or "ready"
        sections["Agents · % · reset UTC"].append(
            f"{agent} · {pct} · {reset} · {status} · {r['model'] or '?'} {r['effort'] or ''}"
        )
    for j in db["active"].values():
        if j["kind"] == "coordinator":
            sections["Coordinator"].insert(0, f"{j['agent']} · {j['reason']} · {j['score']:.2f}")
        sections["Tasks"].append(
            f"{j['agent']} · {j['kind']} · {j['model']} {j['effort'] or ''} · {j['state']}"
        )
    for j in [*db["history"][-3:], *db["active"].values()]:
        sections["Routing"].append(
            f"{j['kind']} · {j.get('detection', 'explicit')} · {j['model']} "
            f"{j.get('effort') or ''} · {j.get('rationale', '?')} · "
            + " · ".join(filter(None, (
                j.get("selection"), j.get("fallback") or "primary", quota_warning(j),
                "eco applied" if j.get("low_eco") == "applied" else "",
            )))
        )
    for j in list(db["pending"].values())[-3:]:
        sections["Routing"].append(f"{j['kind']} · paused · {j.get('fallback', 'no eligible agent')}")
    data = dict(at=now(), sections=sections)
    write(STATE / "dashboard.json", data)
    return data
