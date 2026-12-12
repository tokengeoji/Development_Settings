"""devctl entry point. Never include subprocess diagnostics in user-facing errors."""

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from . import controller, manage, memory, privacy, providers, report, settings, tools
from .core import (
    AGENT,
    BIN,
    EXT,
    KINDS,
    PROFILES,
    ROOT,
    STATE,
    choices,
    config,
    locked,
    read,
    save,
    write,
)
from .intent import detect
from .policy import plan, stack


def parser():
    root = argparse.ArgumentParser(prog="devctl")
    subs = root.add_subparsers(dest="cmd", required=True)
    for name in (
        "status",
        "doctor",
        "diff",
        "stats",
        "devices",
        "backup",
        "rollback",
        "repair",
        "uninstall",
        "jobs",
        "statusline",
    ):
        subs.add_parser(name)
    for name in ("install", "update"):
        sub = subs.add_parser(name)
        sub.add_argument("--config-only", action="store_true")
        sub.add_argument("--desktop", action="store_true")
        sub.add_argument("--extensions", nargs="*", choices=EXT)
        sub.add_argument("--dry-run", action="store_true")
    subs.add_parser("restore").add_argument("index", type=int, default=1, nargs="?")
    subs.add_parser("profile").add_argument("name", choices=PROFILES, nargs="?")
    subs.add_parser("sync").add_argument("action", choices=("import", "export"))
    subs.add_parser("privacy").add_argument("action", choices=("staged", "history", "pre-push"))
    subs.add_parser("quota").add_argument("action", choices=("refresh",))
    sub = subs.add_parser("agents")
    sub.add_argument("action", choices=("scan", "enable", "disable", "adapter"))
    sub.add_argument("agent", nargs="?")
    sub.add_argument("--allow", nargs="+", choices=("unknown", "metered"))
    sub.add_argument("--executable", type=Path)
    sub.add_argument("--kinds", nargs="+", choices=KINDS)
    sub = subs.add_parser("models")
    sub.add_argument("action", choices=("check", "approve"))
    sub.add_argument("agent", nargs="?")
    sub.add_argument("model", nargs="?")
    sub.add_argument("--kind", choices=KINDS, default="code")
    sub.add_argument("--effort")
    sub = subs.add_parser("extensions")
    sub.add_argument(
        "action", choices=("list", "install", "disable", "remove"), default="list", nargs="?"
    )
    sub.add_argument("name", choices=EXT, nargs="?")
    sub = subs.add_parser("memory")
    sub.add_argument(
        "action", choices=("path", "status", "search", "read", "add", "forget", "checkpoint", "resume")
    )
    sub.add_argument("value", nargs="?")
    sub.add_argument("--title")
    sub.add_argument("--type", choices=memory.TYPES[:-1])
    sub.add_argument("--terms", nargs="*", default=[])
    sub.add_argument("--supersedes")
    sub.add_argument("--evidence", default="")
    sub.add_argument("--run")
    sub.add_argument("--index", action="store_true")
    sub = subs.add_parser("config")
    sub.add_argument("action", nargs="?", default="show", choices=("show", "validate", "fit", "memory"))
    sub.add_argument("values", nargs="*")
    sub.add_argument("--scope", choices=("user", "profile", "project"), default="user")
    sub.add_argument("--profile", choices=PROFILES)
    for name in ("route", "routing", "resume", "batch"):
        sub = subs.add_parser(name)
        if name == "routing":
            sub.add_argument("action", choices=("explain", "simulate"))
            sub.add_argument("--text", default="")
        if name == "resume":
            sub.add_argument("key")
        elif name != "batch":
            sub.add_argument("kind", nargs="?", default="auto", choices=(*KINDS, "auto"))
        sub.add_argument("--profile", choices=PROFILES)
        sub.add_argument("--from", dest="sender")
        sub.add_argument("--agent")
        sub.add_argument("--allow-low", action="store_true")
        sub.add_argument("--read-only", action="store_true")
    sub = subs.add_parser("settle")
    sub.add_argument("key")
    sub.add_argument("result", choices=("succeeded", "failed"))
    sub.add_argument("--confirmed-stopped", action="store_true", required=True)
    return root


def setup(args, cfg):
    if args.dry_run:
        return dict(tools=not args.config_only, choices=cfg["extensions"], desktop=args.desktop)
    if args.extensions is not None:
        cfg["extensions"] = sorted(set(args.extensions))
    elif not (STATE / "settings.json").exists() and not cfg["extensions"] and sys.stdin.isatty():
        names = input("Extensions (" + " ".join(EXT) + ") or Enter to skip: ").split()
        cfg["extensions"] = choices(dict(profile=cfg["profile"], extensions=names))["extensions"]
    cfg["desktop"] = args.desktop or cfg.get("desktop", False)
    installed = None if args.config_only else tools.install_tools(cfg["desktop"])
    manage.configure(cfg, refresh=args.cmd == "update", tools=installed)
    return dict(status="verified", extensions=cfg["extensions"])


def agent_command(args, cfg):
    if not AGENT.fullmatch(args.agent or ""):
        raise ValueError("agent ID required")
    a = args.agent
    if args.action == "adapter":
        path = args.executable
        if not path or not path.is_absolute() or not path.is_file() or not os.access(path, os.X_OK):
            raise ValueError("trusted absolute executable required")
        cfg.setdefault("adapters", {})[a] = str(path)
    elif args.action == "approve":
        info = controller.current(cfg, bool(os.getenv("ORCA_TERMINAL_HANDLE")))
        model = info[a]["models"][args.model]
        if (model["efforts"] or args.effort) and args.effort not in model["efforts"]:
            raise ValueError("unsupported effort")
        cfg.setdefault("approved", {}).setdefault(a, {})[args.kind] = [args.model, args.effort]
    else:
        disabled = set(cfg.get("disabled", []))
        (disabled.add if args.action == "disable" else disabled.discard)(a)
        cfg["disabled"] = sorted(disabled)
        cfg.setdefault("consent", {})[a] = args.allow or []
        if args.kinds:
            cfg.setdefault("capabilities", {})[a] = args.kinds
    save(cfg)
    return "saved locally"


def operate(args):
    cmd = args.cmd
    bound = bool(getattr(args, "sender", None) or os.getenv("ORCA_TERMINAL_HANDLE"))
    if cmd == "privacy":
        if args.action == "pre-push":
            return privacy.pre_push(sys.stdin)
        if args.action == "staged":
            privacy.tree()
            return "staged audit passed"
        return dict(commits=privacy.audit())
    if cmd == "statusline":
        providers.statusline(json.load(sys.stdin))
        return
    if cmd == "memory":
        payload = (
            sys.stdin.read(4096)
            if args.action in ("add", "checkpoint") or (args.action == "search" and not args.value)
            else ""
        )
        return memory.operate(args, settings.effective(config())[0], payload)
    if cmd == "batch":
        steps = json.loads(sys.stdin.read(36001))
        if not isinstance(steps, list) or not 1 <= len(steps) <= 3 or (bound and not args.read_only):
            raise ValueError("use 1 to 3 subtasks; Orca batch requires read-only")
        for step in steps:
            if (
                not isinstance(step, dict)
                or set(step) - {"text", "kind"}
                or not isinstance(step.get("text"), str)
                or not 0 < len(step["text"].strip()) <= 12000
                or step.get("kind", "auto") not in (*KINDS, "auto")
            ):
                raise ValueError("invalid subtask")
        results = []
        for step in steps:
            outcome = controller.dispatch(
                step.get("kind", "auto"),
                step["text"],
                bound,
                args.sender,
                args.agent,
                args.allow_low,
                args.read_only,
                profile=args.profile,
            )
            results.append(outcome)
            if outcome["state"] not in ("succeeded", "running"):
                break
        return dict(state=results[-1]["state"], results=results)
    if cmd in ("route", "resume"):
        if cmd == "resume":
            job = controller.database()["pending"][args.key]
            args.agent = args.agent or job.get("only")
            args.profile = args.profile or job.get("profile")
            args.kind, text, args.read_only = job["kind"], job["text"], job["readonly"]
        else:
            text = sys.stdin.read(12001)
        return controller.dispatch(
            args.kind,
            text,
            bound,
            args.sender,
            args.agent,
            args.allow_low,
            args.read_only,
            getattr(args, "key", None),
            args.profile,
        )
    if cmd == "jobs":
        controller.poll()
        db = controller.database()
        return {
            "active": {k: j["state"] for k, j in db["active"].items()},
            "paused": list(db["pending"]),
            "recent": db["history"][-5:],
        }
    if cmd == "settle":
        controller.finish(args.key, args.result)
        return "settled"
    if cmd in ("install", "update") and args.dry_run:
        return setup(args, config())
    with locked():
        cfg, db = config(), controller.database()
        if cmd in (
            "install",
            "update",
            "rollback",
            "restore",
            "repair",
            "uninstall",
            "extensions",
            "sync",
        ):
            if db["active"]:
                raise ValueError("settle active jobs before maintenance")
            if (STATE / "transaction.json").exists() and cmd != "repair":
                raise ValueError("interrupted setup; run repair")
        if cmd in ("install", "update"):
            return setup(args, cfg)
        if cmd == "config":
            if args.action == "validate":
                return dict(valid=True)
            if args.action in ("fit", "memory"):
                layer = settings.layer(cfg, args.scope)
                if args.action == "fit":
                    model, kind, value = args.values
                    layer.setdefault("fit", {}).setdefault(model, {})[kind] = int(value)
                else:
                    settings.require(args.values in (["on"], ["off"]))
                    layer["memory"] = args.values == ["on"]
                save(cfg)
                return "saved locally"
            return settings.describe(cfg, args.profile)
        if cmd == "diff":
            return dict(
                changed=manage.drift(),
                portable=read(ROOT / "choices.json"),
                local={k: cfg[k] for k in ("profile", "extensions")},
            )
        if cmd == "sync":
            privacy.sync(args.action)
            return "choices only; no upload"
        if cmd == "profile":
            if args.name:
                cfg["profile"] = args.name
                save(cfg)
            return cfg["profile"]
        if cmd == "devices":
            return report.devices()
        if cmd == "stats":
            return dict(report.stats(db), recommendations=report.recommendations(db))
        if cmd == "doctor":
            return dict(
                tools={
                    k: bool(shutil.which(k))
                    for k in ("git", "gh", "node", "uv", "codex", "agy", "orca", "devctl-python")
                },
                configuration=dict(valid=True, sources=settings.effective(cfg)[1]),
                drift=manage.drift(),
                devices=report.devices(),
                stack=stack(),
                interrupted=(STATE / "transaction.json").exists(),
                missing=[k for k, v in cfg.get("tools", {}).items() if not Path(v).exists()],
            )
        if cmd == "backup":
            manage.archive(manage.checkpoint(read(manage.MANIFEST, {})))
            return "saved"
        if cmd in ("restore", "rollback"):
            manage.restore(getattr(args, "index", 1))
            return "restored"
        if cmd in ("repair", "uninstall"):
            journal = STATE / "transaction.json"
            if journal.exists():
                manage.apply(read(journal))
                journal.unlink()
                return "recovered interrupted setup"
            manage.configure(cfg, remove=cmd == "uninstall", repair=True)
            return "managed files updated"
        if cmd == "extensions":
            if args.action != "list":
                if not args.name:
                    raise ValueError("extension required")
                selected = set(cfg["extensions"])
                (selected.add if args.action == "install" else selected.discard)(args.name)
                cfg["extensions"] = sorted(selected)
                manage.configure(cfg)
                if args.action == "remove":
                    (tools.STORE / (args.name + ".json")).unlink(missing_ok=True)
                    (STATE / "sources" / args.name / "current.json").unlink(missing_ok=True)
            return dict(available=EXT, enabled=cfg["extensions"])
        if cmd in ("agents", "models") and args.action not in ("scan", "check"):
            return agent_command(args, cfg)
        if cmd == "routing" and args.action == "simulate":
            agents = json.load(sys.stdin)
            db = {}
        elif cmd == "status":
            agents = providers.scan(cfg, bound, refresh=False)
        else:
            agents = controller.current(cfg, bound)
        if cmd == "models":
            known = read(STATE / "catalog.json", {})
            snapshot = {a: sorted(v["models"]) for a, v in agents.items()}
            additions = {a: sorted(set(m) - set(known.get(a, []))) for a, m in snapshot.items()}
            write(STATE / "catalog.json", snapshot)
            return dict(available={a: v["models"] for a, v in agents.items()}, review=additions)
        cfg, _ = settings.effective(cfg, getattr(args, "profile", None))
        if cmd == "routing":
            text = args.text
            if args.kind == "auto" and args.action == "explain" and not text and not sys.stdin.isatty():
                text = sys.stdin.read(12001)
            kind, detection = detect(text, args.kind)
            winner, rows, _ = plan(
                agents, cfg, db, kind, only=args.agent, low=args.allow_low, bound=bound
            )
            return dict(selected=winner, reasons=rows, kind=kind, detection=detection, stack=stack())
        return report.dashboard(cfg, db)


def main():
    os.umask(0o077)
    os.environ["PATH"] = str(BIN) + os.pathsep + os.environ.get("PATH", "")
    args = parser().parse_args()
    try:
        result = operate(args)
        if result is not None:
            print(
                memory.encode(result)
                if args.cmd == "memory"
                else json.dumps(result, ensure_ascii=False, indent=2)
            )
        if isinstance(result, dict) and result.get("state") in (
            "failed",
            "limited",
            "not-started",
            "uncertain",
            "paused",
        ):
            sys.exit(2)
    except (
        OSError,
        subprocess.SubprocessError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        StopIteration,
        IndexError,
    ) as e:
        message = str(e) if type(e) is ValueError and len(str(e)) < 80 else type(e).__name__
        print("devctl:", message, file=sys.stderr)
        sys.exit(1)
