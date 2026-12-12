"""Translate provider interfaces to short-lived, anonymous capacity records."""

import datetime as dt
import json
import os
import re
import select
import shutil
import subprocess
import time
from pathlib import Path

from .core import AGENT, IDENT, STATE, command, now, read, write

TTL = 90
LOCAL = {"codex": "codex", "antigravity": "agy", "claude": "claude"}
FAILURES = (
    ValueError,
    OSError,
    subprocess.SubprocessError,
    KeyError,
    TypeError,
    AttributeError,
    IndexError,
)


def orca(args, data=None, timeout=20):
    payload = json.loads(command(["orca", *args, "--json"], data, timeout=timeout))
    if payload.get("ok") is not True:
        raise ValueError("Orca unavailable")
    return payload["result"]


def catalog(items):
    return {
        m["id"]: {
            "default": m.get("isDefault") is True,
            "fast": m.get("supportsFastMode", False),
            "efforts": [e["value"] for e in m.get("efforts", []) if e.get("value")],
            "normal": m.get("defaultEffort"),
            "vision": m.get("supportsVision"),
            **({"kinds": m["kinds"]} if "kinds" in m else {}),
        }
        for m in items
        if IDENT.fullmatch(m["id"])
    }


def discover(bound=False):
    scope = []
    if bound:
        if os.getenv("ORCA_ENVIRONMENT") not in ("local", None, "") or os.getenv("ORCA_PAIRING_CODE"):
            raise ValueError("run router on the execution host")
        scope = ["--worktree", "path:" + str(Path.cwd())]
    try:
        items = orca(["agent", "installed", *scope])["agents"]
    except FAILURES:
        if bound:
            raise ValueError("Orca host unavailable")
        items = [{"id": a} for a, exe in LOCAL.items() if shutil.which(exe)]
    agents = {}
    for item in items:
        a = item["id"]
        if not AGENT.fullmatch(a) or item.get("enabled") is False:
            continue
        try:
            agents[a] = catalog(orca(["agent", "models", "--agent", a, *scope])["models"])
        except FAILURES:
            agents[a] = {}
    return agents


def window(remaining, reset):
    if isinstance(reset, str):
        reset = dt.datetime.fromisoformat(reset.replace("Z", "+00:00")).timestamp()
    if (
        type(remaining) not in (int, float)
        or not 0 <= remaining <= 100
        or type(reset) not in (int, float)
        or not now() < reset < now() + 366 * 86400
    ):
        raise ValueError("invalid or expired quota")
    return [remaining, int(reset)]


def capacity(billing="unknown", groups=None, login=False):
    return dict(login=login is True, billing=billing, groups=groups or {}, at=now())


def codex_limits(account, result):
    if not account:
        return capacity()
    if account["type"] != "chatgpt":
        return capacity("metered", login=account["type"] == "apiKey")
    plan = account.get("planType", "")
    billing = (
        "subscription"
        if plan in ("plus", "pro", "prolite", "promax", "team", "business", "enterprise", "edu", "go")
        else ("metered" if "usage" in plan else "unknown")
    )
    limits = result.get("rateLimitsByLimitId") or {}
    windows = []
    for hint, limit in [("codex", result.get("rateLimits")), *limits.items()]:
        if not limit:
            continue
        key = limit.get("limitId") or hint
        if key != "codex" and ("review" in key or "spark" in key):
            continue
        if limit.get("rateLimitReachedType"):
            windows.append(window(0, now() + TTL))
        for slot in ("primary", "secondary"):
            w = limit.get(slot)
            if w:
                windows.append(window(100 - w["usedPercent"], w["resetsAt"]))
    return capacity(billing, {"codex": windows}, True)


def app_server():
    proc = subprocess.Popen(
        ["codex", "app-server", "--listen", "stdio://"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        bufsize=0,
    )
    buffer = b""
    deadline = time.monotonic() + 16

    def rpc(method, number=None, params=None):
        nonlocal buffer
        msg = dict(method=method)
        if number is not None:
            msg.update(id=number, params=params)
        proc.stdin.write((json.dumps(msg) + "\n").encode())
        while number is not None:
            while b"\n" not in buffer:
                wait = deadline - time.monotonic()
                if wait <= 0 or not select.select([proc.stdout], [], [], wait)[0]:
                    raise ValueError("app-server timeout")
                chunk = os.read(proc.stdout.fileno(), 65536)
                if not chunk or len(buffer) > 4000000:
                    raise ValueError("app-server unavailable")
                buffer += chunk
            line, buffer = buffer.split(b"\n", 1)
            answer = json.loads(line)
            if answer.get("id") == number:
                return answer["result"]

    try:
        rpc("initialize", 1, {"clientInfo": {"name": "devctl", "version": "5.0.0"}})
        rpc("initialized")
        account = rpc("account/read", 2, {"refreshToken": False}).get("account")
        rates = rpc("account/rateLimits/read", 3) if (account or {}).get("type") == "chatgpt" else {}
        models = {}
        if account:
            try:
                for model in rpc("model/list", 4, {}).get("data", []):
                    mid = model.get("model") or model["id"]
                    if IDENT.fullmatch(mid):
                        models[mid] = dict(
                            default=model.get("isDefault", False),
                            fast="fast" in (model.get("additionalSpeedTiers") or []),
                            efforts=[
                                e["reasoningEffort"] for e in model.get("supportedReasoningEfforts", [])
                            ],
                            normal=model.get("defaultReasoningEffort"),
                        )
            except FAILURES:
                pass
        return codex_limits(account, rates), models
    finally:
        proc.stdin.close()
        proc.terminate()
        try:
            proc.wait(2)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        proc.stdout.close()


def agy_limits(payload):
    data = payload["command"]["data"]
    groups = {}
    invalid = set()
    for group in data["groups"]:
        buckets = group["buckets"]
        labels = " ".join(
            str(group.get(key, ""))
            for key in ("id", "name", "group_name", "display_name", "label", "models")
        )
        labels += " " + " ".join(str(b["id"]) for b in buckets)
        labels = labels.lower()
        family = (
            "gemini"
            if "gemini" in labels
            else "other"
            if ("claude" in labels or "gpt" in labels)
            else None
        )
        if family:
            pool = "agy-" + family
            # Unused pools can lack reset times. Reject the entire affected
            # pool, never the independent one or just its limiting window.
            try:
                for b in buckets:
                    if not b["window"] or type(b["remaining_fraction"]) not in (int, float):
                        raise ValueError("invalid window")
                    groups.setdefault(pool, []).append(
                        window(b["remaining_fraction"] * 100, b["reset_time"])
                    )
            except (ValueError, KeyError, TypeError, OverflowError):
                invalid.add(pool)
    for pool in invalid:
        groups.pop(pool, None)
    # Official usage is unavailable on Gemini API keys.
    billing = "subscription" if groups else "unknown"
    if data.get("metered") or data.get("billing") in ("api", "metered"):
        billing = "metered"
    elif data.get("plan") in ("free", "unknown"):
        billing = "unknown"
    return capacity(billing, groups, bool(data["groups"]))


def statusline(payload):
    rates = payload.get("rate_limits") or {}
    wins = [
        window(100 - rates[k]["used_percentage"], rates[k]["resets_at"])
        for k in ("five_hour", "seven_day")
        if rates.get(k)
    ]
    write(STATE / "claude.json", capacity("subscription", {"claude": wins}, bool(wins)))


def plugin(agent, adapters):
    # An explicit, local, owner-selected executable. No shell, no prompt or history.
    path = adapters.get(agent)
    if not path or not os.path.isabs(path):
        return None
    info = json.loads(command([path, "probe"]))
    if info.get("billing") not in ("metered", "subscription", "unknown"):
        raise ValueError("unsupported billing")
    pool = info["pool"]
    if not AGENT.fullmatch(pool):
        raise ValueError("bad pool")
    limits = [window(w["remaining"], w["reset"]) for w in info["windows"]]
    return capacity(info["billing"], {pool: limits}, info["login"])


def probe(agent, cfg, models):
    try:
        custom = plugin(agent, cfg.get("adapters", {}))
        if custom:
            return custom
        if agent == "codex":
            result, fallback = app_server()
            if not models:
                models.update(fallback)
            return result
        if agent == "antigravity":
            result = agy_limits(json.loads(command(["agy", "usage", "--json"])))
            if not models:
                listed = command(["agy", "models"])
                for name in re.findall(r"\bgemini-[a-z0-9.-]+", listed):
                    base, _, level = name.rpartition("-")
                    effort = level if level in ("low", "medium", "high", "xhigh") else None
                    spec = models.setdefault(
                        base if effort else name,
                        dict(default=False, efforts=[], normal=None, fast=False),
                    )
                    if effort:
                        spec["efforts"].append(effort)
            return result
        if agent == "claude":
            auth = json.loads(command(["claude", "auth", "status", "--json"]))
            if auth.get("loggedIn") is True:
                if auth.get("authMethod") != "claude.ai":
                    return capacity("metered", login=True)
                return read(STATE / "claude.json", capacity("unknown", login=True))
    except FAILURES:
        pass
    return capacity()


def scan(cfg, bound=False, refresh=True):
    agents = discover(bound)
    if not bound:
        for agent, path in cfg.get("adapters", {}).items():
            if agent not in agents and os.path.isfile(path) and not shutil.which("orca"):
                try:
                    agents[agent] = catalog(json.loads(command([path, "models"])))
                except FAILURES:
                    continue
    cached = read(STATE / "cache.json", {})
    result = {}
    for agent, models in agents.items():
        previous = cached.get(agent, {}).get("quota", {})
        reset = min((r for wins in previous.get("groups", {}).values() for _, r in wins), default=0)
        if not refresh and now() - previous.get("at", 0) < TTL and now() < reset:
            quota = previous
        else:
            if agent in cfg.get("disabled", []):
                quota = capacity()
            else:
                quota = probe(agent, cfg, models)
        result[agent] = dict(models=models, quota=quota)
    write(STATE / "cache.json", result)
    return result
