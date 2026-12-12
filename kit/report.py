"""Only aggregates and public policy labels reach the localhost dashboard."""

import os
import platform
import shutil
from collections import Counter
from pathlib import Path

from .core import STATE, now, read, write
from .manage import BACKUPS, drift
from .policy import plan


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
    h = db["history"]
    tokens = [j["tokens"] for j in h if j["tokens"] is not None]
    return dict(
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
    for kind in sorted({j["kind"] for j in db["history"]}):
        runs = [j for j in db["history"] if j["kind"] == kind and j["tokens"]]
        if len(runs) >= 5 and sum(j["tokens"] > j["budget"] for j in runs) > len(runs) / 2:
            recs.append(kind + " · try eco and shorten context")
        if len(runs) >= 5 and sum(j["state"] == "failed" for j in runs) >= 3:
            recs.append(kind + " · review failures before choosing quality")
        candidates = {}
        for j in db["history"]:
            if j["kind"] == kind:
                candidates.setdefault(j["model"], []).append(j["state"] == "succeeded")
        rates = {m: sum(values) / len(values) for m, values in candidates.items() if len(values) >= 5}
        if len(rates) > 1 and max(rates.values()) - min(rates.values()) >= 0.2:
            recs.append(
                f"{kind} · review {max(rates, key=rates.get)} · observed success · approval required"
            )
    return recs


def dashboard(cfg, db):
    agents = read(STATE / "cache.json", {})
    winner, rows, _ = plan(agents, cfg, db, "coordinator")
    metrics = stats(db)

    def fmt(obj):
        return " · ".join(f"{k} {v}" for k, v in obj.items()) or "—"

    sections = {
        "Coordinator": [f"{winner} · weighted share" if winner else "paused / unknown", cfg["profile"]],
        "Agents · % · reset UTC": [],
        "Quota pools": [],
        "Routing": [],
        "Recent outcomes": [f"{j['kind']} · {j['model']} · {j['state']}" for j in db["history"][-5:]],
        "Tasks": [fmt(metrics["distribution"]), fmt(metrics["outcomes"])],
        "Usage": [
            f"{metrics['tokens'] or 'unknown'} tokens · {metrics['measured']} samples",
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
            fresh = now() - observed < 90 and all(r > now() for _, r in wins)
            value = f"{min(w[0] for w in wins):.1f}%" if fresh else "unknown"
            sections["Quota pools"].append(f"{pool} · {value} · {len(wins)} windows")
    for agent, r in rows.items():
        reset = (
            datetime.datetime.fromtimestamp(r["reset"], datetime.timezone.utc).strftime("%m-%d %H:%M")
            if r["reset"]
            else "?"
        )
        pct = "unknown" if r["remaining"] is None else f"{r['remaining']:.1f}%"
        sections["Agents · % · reset UTC"].append(
            f"{agent} · {pct} · {reset} · {r['reason'] or 'ready'} · {r['model'] or '?'} {r['effort'] or ''}"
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
            f"{j.get('fallback') or 'primary'}"
        )
    for j in list(db["pending"].values())[-3:]:
        sections["Routing"].append(f"{j['kind']} · paused · {j.get('fallback', 'no eligible agent')}")
    data = dict(at=now(), sections=sections)
    write(STATE / "dashboard.json", data)
    return data
