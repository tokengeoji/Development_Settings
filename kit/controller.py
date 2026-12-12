"""Serialize admissions, not execution. An uncertain launch holds its reservation."""

import hashlib
import json
import os
import re
import subprocess
import time
from pathlib import Path

from .core import STATE, command, config, locked, now, read, run, save, write
from .policy import BUDGET, plan, stack
from .providers import FAILURES, orca, scan

DB = STATE / "jobs.json"


def database():
    return read(DB, dict(active={}, history=[], pending={}, credits={}))


def fingerprint(value):
    return hashlib.sha256(value.encode()).hexdigest()[:16]


def workspace():
    try:
        root = command(["git", "rev-parse", "--show-toplevel"]).strip()
        common = command(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"]).strip()
        return fingerprint(common), root
    except FAILURES:
        return fingerprint(str(Path.cwd())), str(Path.cwd())


def snapshot(db):
    write(DB, db)
    from .report import dashboard

    dashboard(config(), db)


def current(cfg, bound):
    agents = scan(cfg, bound)
    for agent, info in agents.items():
        if agent in ("codex", "antigravity"):
            continue
        for name, model in info["models"].items():
            if model["default"] and agent not in cfg.get("defaults", {}):
                cfg.setdefault("defaults", {})[agent] = name
                save(cfg)
    return agents


def finish(key, state, tokens=None):
    with locked():
        db = database()
        job = db["active"].pop(key, None)
        if not job:
            return
        if state == "limited":
            db.setdefault("limits", {})[job["pool"]] = max(now() + 90, job.get("reset") or 0)
        item = {k: job[k] for k in ("agent", "model", "effort", "kind", "budget", "start", "pool")}
        item.update(key=key, state=state, seconds=max(0, now() - job["start"]), tokens=tokens)
        db["history"] = (db["history"] + [item])[-500:]
        snapshot(db)
        try:
            current(config(), job["bound"])
        except FAILURES:
            write(STATE / "cache.json", {})
        snapshot(db)


def direct_args(job, cfg):
    agent, model, effort = job["agent"], job["model"], job["effort"]
    if agent in cfg.get("adapters", {}):
        return [cfg["adapters"][agent], "run", model, effort or ""]
    if agent == "codex":
        args = ["codex", "exec", "--ephemeral", "--json", "-m", model]
        if job["readonly"]:
            args += ["--sandbox", "read-only"]
        if effort:
            args += ["-c", "model_reasoning_effort=" + json.dumps(effort)]
        if cfg["profile"] == "original" and job["fast"]:
            args += ["-c", 'service_tier="fast"']
        return args + ["-"]
    if agent == "antigravity":
        return [
            "agy",
            "--sandbox",
            *(["--mode", "plan"] if job["readonly"] else []),
            "--input-format",
            "stream-json",
            "--output-format",
            "stream-json",
            "--model",
            model,
            *(["--effort", effort] if effort else []),
        ]
    return [
        "claude",
        "--model",
        model,
        "--output-format",
        "json",
        *(["--effort", effort] if effort else []),
        "-p",
    ]


def parse_output(stdout):
    texts, total = [], 0
    for line in stdout.splitlines():
        try:
            msg = json.loads(line)
            if msg.get("event") == "result":
                msg = msg["result"]
            usage = msg.get("usage", {})
            total += int(usage.get("input_tokens", 0)) + int(usage.get("output_tokens", 0))
            item = msg.get("item", {})
            if msg.get("type") == "item.completed" and item.get("type") == "agent_message":
                texts.append(item["text"])
            elif isinstance(msg.get("result"), str):
                texts.append(msg["result"])
            elif isinstance(msg.get("response"), str):
                texts.append(msg["response"])
        except FAILURES:
            continue
    return "\n".join(texts)[-3000:], total or None


def admit(kind, text, bound, sender, only, low, readonly, resume=None):
    sender = sender or os.getenv("ORCA_TERMINAL_HANDLE")
    if os.getenv("DEVCTL_WORKER") or os.getenv("ORCA_DISPATCH_ID"):
        raise ValueError("nested routing forbidden")
    project, root = workspace()
    key = fingerprint(project + "\n" + " ".join(text.split()))
    with locked():
        db, cfg = database(), config()
        if len(db["active"]) >= 3 or key in db["active"]:
            raise ValueError("worker capacity or duplicate")
        for job in db["active"].values():
            if job["project"] == project and not (readonly and job["readonly"]):
                raise ValueError("workspace reserved")
            if sender and job.get("worker") == sender:
                raise ValueError("nested routing forbidden")
        if any(h["key"] == key and now() - h["start"] - h["seconds"] < 300 for h in db["history"]):
            raise ValueError("recent duplicate")
        if resume and (key != resume or key not in db["pending"]):
            raise ValueError("wrong workspace or checkpoint")
        agents = current(cfg, bound)
        winner, rows, credits = plan(agents, cfg, db, kind, only=only, low=low, bound=bound)
        if not winner:
            db["pending"][key] = dict(
                project=project, kind=kind, text=text, readonly=readonly, only=only
            )
            snapshot(db)
            return key, None, rows
        db["pending"].pop(key, None)
        db["credits"][kind] = credits
        r = rows[winner]
        budget = BUDGET[cfg["profile"]]
        job = dict(
            agent=winner,
            kind=kind,
            project=project,
            model=r["model"],
            effort=r["effort"],
            pool=r["pool"],
            reset=r.get("reset"),
            reserve=max(1, budget // 1000),
            budget=budget,
            fast=agents[winner]["models"][r["model"]].get("fast", False),
            readonly=readonly,
            bound=bound,
            state="starting",
            start=now(),
            score=r["score"],
            reason="weighted share",
            attempts=0,
        )
        db["active"][key] = job
        snapshot(db)
        return key, job, root


def update(key, **fields):
    with locked():
        db = database()
        if key not in db["active"]:
            return
        db["active"][key].update(fields)
        snapshot(db)


def dispatch(kind, text, bound=False, sender=None, only=None, low=False, readonly=False, resume=None):
    if not text.strip() or len(text) > 12000 or (low and not only):
        raise ValueError("provide focused task and name any low-quota override")
    key, job, detail = admit(kind, text, bound, sender, only, low, readonly, resume)
    if not job:
        return dict(key=key, state="paused", reasons=detail)
    prompt = (
        "DEVCTL_WORKER. Never delegate, route, launch agents or call devctl. "
        "Stop at a safe boundary on limit errors. Return outcome, evidence and remaining work. "
        f"Role: {kind}. Target budget {job['budget']} tokens. Stack: {','.join(stack())}. "
        + ("Read only. Do not modify anything. " if readonly else "")
        + "\n"
        + text
    )
    if bound:
        args = [
            "orca",
            "orchestration",
            "worker-start",
            "--agent",
            job["agent"],
            "--worktree",
            "path:" + detail,
            "--spec-file",
            "-",
            "--model",
            job["model"],
            "--json",
        ]
        if sender:
            args += ["--from", sender]
        if job["effort"]:
            args += ["--effort", job["effort"]]
    else:
        args = direct_args(job, config())
        if args[0] == "agy":
            prompt = json.dumps(dict(event="user", message=dict(content=prompt))) + "\n"
    for attempt in range(3):
        if attempt:
            with locked():
                cfg, db = config(), database()
                db["active"].pop(key)
                retry, rows, _ = plan(current(cfg, bound), cfg, db, kind, only=job["agent"], bound=bound)
            if not retry or rows[retry]["model"] != job["model"]:
                finish(key, "not-started")
                return dict(key=key, state="not-started")
        try:
            proc = run(
                args, prompt, timeout=120 if bound else 3600, env={**os.environ, "DEVCTL_WORKER": "1"}
            )
            break
        except OSError as error:
            # exec itself failed, so no provider request or worker could exist.
            if attempt == 2 or error.errno not in (11, 12, 26):
                finish(key, "not-started")
                return dict(key=key, state="not-started")
            time.sleep(1 + attempt)
            update(key, attempts=attempt + 1)
        except subprocess.TimeoutExpired:
            update(key, state="uncertain")
            return dict(key=key, state="uncertain")
    if bound:
        try:
            receipt = json.loads(proc.stdout)["result"]
            dispatch_id = receipt.get("dispatchId") or receipt["dispatch"]["id"]
            worker = receipt.get("terminal") or receipt.get("worker", {}).get("agentTerminalHandle")
            if not dispatch_id:
                raise ValueError("no receipt")
            update(key, state="running", dispatch=dispatch_id, worker=worker)
            return dict(key=key, state="running", agent=job["agent"])
        except FAILURES:
            update(key, state="uncertain")
            return dict(key=key, state="uncertain")
    write(STATE / "raw" / key, (proc.stdout + "\n" + proc.stderr).encode())
    answer, tokens = parse_output(proc.stdout)
    state = "succeeded" if proc.returncode == 0 else "failed"
    if re.search(r'"status"\s*:\s*"ERROR"|"type"\s*:\s*"turn.failed"', proc.stdout):
        state = "failed"
    if state == "failed" and re.search(
        r"rate.limit|quota.exceeded|insufficient.quota", proc.stdout + proc.stderr, re.I
    ):
        state = "limited"
    finish(key, state, tokens)
    return dict(key=key, state=state, answer=answer if state == "succeeded" else "", tokens=tokens)


def poll():
    for key, job in list(database()["active"].items()):
        if not job.get("dispatch"):
            continue
        details = orca(["orchestration", "worker-show", "--dispatch", job["dispatch"], "--full"])
        outcome = details["projection"]["outcome"]
        if outcome in ("succeeded", "failed"):
            finish(key, outcome)
        else:
            update(
                key,
                state="waiting" if details["projection"]["attention"]["requiresAction"] else "running",
            )
    return database()["active"]
