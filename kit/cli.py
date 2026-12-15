"""devctl entry point. Never include subprocess diagnostics in user-facing errors."""

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from . import agents as agent_store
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


class DevctlParser(argparse.ArgumentParser):
    def error(self, message):
        if self.prog.split()[1:2] == ["workflow"]:
            self.print_usage(sys.stderr)
            self.exit(1, f"{self.prog}: invalid workflow arguments\n")
        super().error(message)


def in_range(maximum):
    def convert(value):
        number = int(value)
        if not 1 <= number <= maximum:
            raise argparse.ArgumentTypeError("round limit out of range")
        return number

    return convert


def parser():
    root = DevctlParser(prog="devctl")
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
        sub.add_argument("--agents", nargs="+")
        sub.add_argument("--skip-agents", action="store_true")
        sub.add_argument("--upgrade", action="store_true")
        sub.add_argument("--dry-run", action="store_true")
    subs.add_parser("restore").add_argument("index", type=int, default=1, nargs="?")
    subs.add_parser("profile").add_argument("name", choices=PROFILES, nargs="?")
    subs.add_parser("sync").add_argument("action", choices=("import", "export"))
    subs.add_parser("privacy").add_argument("action", choices=("staged", "history", "pre-push"))
    subs.add_parser("quota").add_argument("action", choices=("refresh",))
    subs.add_parser("agy").add_argument(
        "action", choices=("on", "off", "reset", "trace", "status", "hook")
    )
    sub = subs.add_parser("agents")
    sub.add_argument(
        "action", choices=("status", "install", "scan", "enable", "disable", "adapter")
    )
    sub.add_argument("agent", nargs="?")
    sub.add_argument("--agents", nargs="+")
    sub.add_argument("--skip-agents", action="store_true")
    sub.add_argument("--upgrade", action="store_true")
    sub.add_argument("--dry-run", action="store_true")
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
        "action",
        choices=("path", "status", "search", "read", "add", "forget", "checkpoint", "resume"),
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
    sub.add_argument(
        "action", nargs="?", default="show", choices=("show", "validate", "fit", "memory", "workflow", "quota")
    )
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
    workflow = subs.add_parser(
        "workflow", description="Consensus via Codex Astra/max and Gemini Neon/xhigh. "
        "Eligible objective and project context are shared with both providers; "
        "sanitized workflow records stay in local state."
    )
    actions = workflow.add_subparsers(dest="action", required=True)
    for name in ("run", "plan", "status", "resume", "forget"):
        sub = actions.add_parser(name)
        sub.add_argument("--json", action="store_true")
        if name in ("run", "plan"):
            sub.add_argument("--profile", choices=PROFILES)
            sub.add_argument("--from", dest="sender")
            sub.add_argument("--agent", help="select a provider for execution tasks only")
            sub.add_argument("--files", nargs="+", default=[], help="relative paths for planning context")
            sub.add_argument("--max-rounds", type=in_range(5))
            sub.add_argument("--review-rounds", type=in_range(3))
            sub.add_argument("--dry-run", action="store_true")
            sub.add_argument("--no-exec", action="store_true")
            if name == "run":
                sub.add_argument("--native-turn", help=argparse.SUPPRESS)
            else:
                sub.set_defaults(native_turn=None)
        elif name == "status":
            sub.add_argument("id", nargs="?")
            sub.add_argument("--details", action="store_true")
        else:
            sub.add_argument("id")
            if name == "resume":
                sub.add_argument("--from", dest="sender")
                input_mode = sub.add_mutually_exclusive_group()
                input_mode.add_argument("--evidence", action="store_true")
                input_mode.add_argument("--input", action="store_true")
                sub.add_argument("--execute", action="store_true")
                sub.add_argument("--retry-readonly", action="store_true")
    sub = subs.add_parser("settle")
    sub.add_argument("key")
    sub.add_argument("result", choices=("succeeded", "failed"))
    sub.add_argument("--confirmed-stopped", action="store_true", required=True)
    return root


def setup(args, cfg, caller_path=None):
    selected = agent_store.resolve_selection(
        getattr(args, "agents", None), skip=getattr(args, "skip_agents", False)
    )
    upgrade = getattr(args, "upgrade", False) or args.cmd == "update"
    if args.dry_run:
        return dict(
            dry_run=True,
            tools=not args.config_only,
            choices=cfg["extensions"],
            desktop=args.desktop,
            agents=agent_store.plan_install(selected, upgrade=upgrade, cfg=cfg, caller_path=caller_path),
            workflow=settings.effective(cfg)[0]["workflow"],
            workflow_data="Structured context goes to Codex and Gemini. Sanitized records are local.",
        )
    if args.extensions is not None:
        cfg["extensions"] = sorted(set(args.extensions))
    elif not (STATE / "settings.json").exists() and not cfg["extensions"] and sys.stdin.isatty():
        names = input("Extensions (" + " ".join(EXT) + ") or Enter to skip: ").split()
        cfg["extensions"] = choices(dict(profile=cfg["profile"], extensions=names))["extensions"]
    cfg["desktop"] = args.desktop or cfg.get("desktop", False)
    installed = (
        None
        if args.config_only
        else tools.install_tools(
            cfg["desktop"], selected_agents=selected, upgrade=upgrade, cfg=cfg
        )
    )
    manage.configure(cfg, refresh=args.cmd == "update", tools=installed)
    return dict(
        status="verified",
        extensions=cfg["extensions"],
        agents=agent_store.status_all(selected, cfg=cfg, caller_path=caller_path) if selected else {},
    )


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


def configure_workflow(args, cfg):
    if not args.values:
        raise ValueError("workflow configuration requires a field")
    field, *values = args.values
    field = field.replace("-", "_")
    layer = settings.layer(cfg, args.scope)
    workflow = layer.setdefault("workflow", {})
    if field == "reset":
        if not values:
            layer.pop("workflow", None)
        elif len(values) == 1 and values[0].replace("-", "_") in settings.WORKFLOW:
            workflow.pop(values[0].replace("-", "_"), None)
            if not workflow:
                layer.pop("workflow")
        else:
            raise ValueError("invalid workflow reset")
    elif field == "mode" and len(values) == 1:
        workflow[field] = values[0]
    elif field in settings.ROUNDS and len(values) == 1:
        workflow[field] = int(values[0])
    elif field in settings.ROLES and len(values) == 2:
        model, effort = values
        agent, kind = settings.ROLES[field]
        workflow[field] = dict(agent=agent, model=model, effort=effort)
        settings.validate(cfg)
        if model not in settings.defaults()["models"][agent]:
            info = providers.workflow_scan(agent, cfg, bool(os.getenv("ORCA_TERMINAL_HANDLE")), invalidate=True)
            if effort not in info.get(agent, {}).get("models", {}).get(model, {}).get("efforts", ()):
                raise ValueError("workflow model or effort unavailable")
    else:
        raise ValueError("invalid workflow field or arguments")
    save(cfg)
    return settings.describe(cfg, args.profile)


def configure_quota(args, cfg):
    if not args.values:
        raise ValueError("quota configuration requires a field")
    field, *values = args.values
    field = field.replace("-", "_")
    layer = settings.layer(cfg, args.scope)
    quota = layer.setdefault("quota", {})
    if field == "reset":
        if not values:
            quota.clear()
        elif len(values) == 1 and (key := values[0].replace("-", "_")) in settings.QUOTA:
            quota.pop(key, None)
        else:
            raise ValueError("invalid quota reset")
    elif field in settings.QUOTA and len(values) == 1:
        if field == "low_eco":
            if values[0] not in ("on", "off"):
                raise ValueError("low_eco expects on or off")
            quota[field] = values[0] == "on"
        else:
            quota[field] = float(values[0])
    else:
        raise ValueError("invalid quota field or arguments")
    if not quota:
        del layer["quota"]
    save(cfg)
    return describe_configuration(cfg, args.profile)


def describe_configuration(cfg, profile=None):
    result = settings.describe(cfg, profile)
    effective, _ = settings.effective(cfg, profile)
    result["quota_cache"] = report.quota_cache(effective, controller.database())
    return result


def operate(args, caller_path=None):
    cmd = args.cmd
    if cmd == "workflow":
        from . import workflow

        payload = ""
        if args.action in ("run", "plan") or getattr(args, "evidence", False) or getattr(args, "input", False):
            raw = sys.stdin.buffer.read(32769)
            if len(raw) > 32768:
                raise ValueError("workflow stdin exceeds its input budget")
            payload = raw.decode("utf-8")
        return workflow.operate(args, payload)
    if cmd == "agy":
        from .agy import operate as native

        return native(args.action)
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
        controller.batch_limit(steps)
        if bound and not args.read_only:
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
        results = controller.batch_dispatch(
            steps, lambda step: controller.dispatch(
                step.get("kind", "auto"), step["text"], bound, args.sender, args.agent,
                args.allow_low, args.read_only, profile=args.profile,
                explicit_profile=bool(args.profile),
            )
        )
        return dict(state=results[-1]["state"], results=results)
    if cmd in ("route", "resume"):
        explicit_profile = bool(args.profile)
        if cmd == "resume":
            job = controller.database()["pending"][args.key]
            if not explicit_profile:
                explicit_profile = job.get("explicit_profile", bool(job.get("profile")))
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
            explicit_profile=explicit_profile,
        )
    if cmd == "jobs":
        controller.poll()
        db = controller.database()
        return {
            "active": {k: j["state"] for k, j in db["active"].items()},
            "paused": list(db["pending"]),
            "recent": db["history"][-5:],
            "active_warnings": {
                key: {field: job[field] for field in controller.RESULT_FIELDS if field in job}
                for key, job in db["active"].items() if job.get("warning")
            },
        }
    if cmd == "settle":
        controller.finish(args.key, args.result)
        return "settled"
    if cmd in ("install", "update") and args.dry_run:
        return setup(args, config(), caller_path)
    if cmd == "agents" and args.action == "status":
        cfg = config()
        selected = agent_store.resolve_selection(
            args.agents or ([args.agent] if args.agent else None), skip=args.skip_agents
        )
        return dict(
            default_agents=list(agent_store.DEFAULT_AGENTS),
            path=agent_store.path_status(caller_path),
            permissions=manage.permissions_status(),
            launch=manage.launch_status(),
            usage=dict(manage.usage_status(), dependencies=agent_store.usage_dependencies(caller_path)),
            agents=agent_store.status_all(selected, cfg=cfg, caller_path=caller_path),
        )
    if cmd == "agents" and args.action == "install" and args.dry_run:
        cfg = config()
        selected = agent_store.resolve_selection(
            args.agents or ([args.agent] if args.agent else None), skip=args.skip_agents
        )
        return agent_store.install_agents(
            selected, upgrade=args.upgrade, dry_run=True, cfg=cfg, caller_path=caller_path
        )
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
            return setup(args, cfg, caller_path)
        if cmd == "config":
            if args.action == "validate":
                return dict(valid=True)
            if args.action == "workflow":
                return configure_workflow(args, cfg)
            if args.action == "quota":
                return configure_quota(args, cfg)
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
            return describe_configuration(cfg, args.profile)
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
            from .agy import operate as native

            effective, sources = settings.effective(cfg)
            return dict(
                agy=native("status"),
                agents=agent_store.status_all(cfg=cfg, caller_path=caller_path),
                permissions=manage.permissions_status(),
                launch=manage.launch_status(),
                usage=dict(manage.usage_status(), dependencies=agent_store.usage_dependencies(caller_path)),
                path=agent_store.path_status(caller_path),
                tools={
                    k: bool(shutil.which(k))
                    for k in (
                        "git",
                        "gh",
                        "node",
                        "uv",
                        "codex",
                        "agy",
                        "claude",
                        "orca",
                        "devctl-python",
                    )
                },
                configuration=dict(valid=True, sources=sources, workflow=effective["workflow"],
                                   quota=effective["quota"], quota_cache=report.quota_cache(effective, db)),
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
                manage.clear_journal()
                return "recovered interrupted setup"
            recreated = manage.configure(cfg, remove=cmd == "uninstall", repair=True)
            if recreated:
                return dict(status="managed files updated", recreated_startup=recreated,
                            previous_user_content="unavailable")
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
        if cmd == "agents" and args.action == "install":
            if db["active"]:
                raise ValueError("settle active jobs before maintenance")
            if (STATE / "transaction.json").exists():
                raise ValueError("interrupted setup; run repair")
            selected = agent_store.resolve_selection(
                args.agents or ([args.agent] if args.agent else None), skip=args.skip_agents
            )
            outcome = agent_store.install_agents(
                selected, upgrade=args.upgrade, dry_run=False, cfg=cfg, caller_path=caller_path
            )
            merged = dict(cfg.get("tools", {}))
            for binary, exe in outcome["binaries"].items():
                merged[binary] = str(exe)
            manage.configure(cfg, tools=merged)
            outcome["permissions"] = manage.permissions_status()
            outcome.pop("binaries", None)
            return outcome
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
            cache = read(STATE / "cache.json", {})
            for info in cache.values():
                info.pop("local_catalog", None)
            write(STATE / "cache.json", cache)
            known = read(STATE / "catalog.json", {})
            snapshot = {a: sorted(v["models"]) for a, v in agents.items()}
            additions = {a: sorted(set(m) - set(known.get(a, []))) for a, m in snapshot.items()}
            write(STATE / "catalog.json", snapshot)
            return dict(available={a: v["models"] for a, v in agents.items()}, review=additions)
        cfg, _ = settings.effective(cfg, getattr(args, "profile", None))
        if cmd == "routing":
            text = args.text
            if (
                args.kind == "auto"
                and args.action == "explain"
                and not text
                and not sys.stdin.isatty()
            ):
                text = sys.stdin.read(12001)
            kind, detection = detect(text, args.kind)
            winner, rows, _ = plan(
                agents, cfg, db, kind, only=args.agent, low=args.allow_low, bound=bound,
                explicit_profile=bool(args.profile),
            )
            return dict(selected=winner, reasons=rows, kind=kind, detection=detection, stack=stack())
        return report.dashboard(cfg, db)


def main():
    os.umask(0o077)
    caller_path = os.environ.get("PATH", os.defpath)
    os.environ["PATH"] = str(BIN) + os.pathsep + caller_path
    args = parser().parse_args()
    try:
        result = operate(args, caller_path)
        if args.cmd == "workflow":
            from . import workflow

            code = workflow.exit_code(args.action, result)
            print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else workflow.render(result))
            return sys.exit(code)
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
        if args.cmd == "workflow" and args.json:
            error = str(e) if type(e) is ValueError and len(str(e)) < 180 else "invalid workflow operation"
            print(json.dumps({"error": error}, ensure_ascii=False))
            sys.exit(1)
        message = str(e) if type(e) is ValueError and len(str(e)) < 180 else type(e).__name__
        print("devctl:", message, file=sys.stderr)
        sys.exit(1)
