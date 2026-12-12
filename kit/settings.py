"""The portable policy has no executable paths. All overrides are user-local."""

import json
import re
from pathlib import Path

from .core import AGENT, IDENT, KINDS, PROFILES, ROOT, STATE, choices, workspace

LEVELS = ("none", "minimal", "low", "medium", "high", "xhigh")
LOCAL = STATE / "settings.json"
ID = re.compile("[a-f0-9]{16}")


def require(test):
    if not test:
        raise ValueError("invalid devctl configuration")


def unique(items):
    obj = dict(items)
    require(len(obj) == len(items))
    return obj


def source(path):
    require(not path.is_symlink() and path.is_file() and path.stat().st_size <= 512000)
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)


def validate_fit(matrix):
    require(isinstance(matrix, dict))
    for model, kinds in matrix.items():
        require(IDENT.fullmatch(model) and isinstance(kinds, dict))
        for kind, score in kinds.items():
            require(kind in KINDS and type(score) is int and 0 <= score <= 100)


def validate_defaults(data):
    require(set(data) == {"profiles", "models", "tasks"})
    require(set(data["tasks"]) == set(KINDS) and set(data["profiles"]) == set(PROFILES))
    require(set(data["models"]) == {"codex", "antigravity"})
    for preferred, minimum, label in data["tasks"].values():
        require(preferred in LEVELS and minimum in LEVELS and isinstance(label, str))
    for models in data["models"].values():
        validate_fit(models)
    for profile in data["profiles"].values():
        require(
            set(profile) == {"budget", "prefer"}
            and type(profile["budget"]) is int
            and 100 <= profile["budget"] <= 20000
        )
        for agent, model in profile["prefer"].items():
            require(model in data["models"][agent])
    return data


def defaults():
    return validate_defaults(source(ROOT / "defaults.json"))


def validate(cfg):
    fields = {
        "profile",
        "extensions",
        "desktop",
        "disabled",
        "adapters",
        "tools",
        "approved",
        "defaults",
        "consent",
        "capabilities",
        "fit",
        "profiles",
        "projects",
        "memory",
    }
    require(isinstance(cfg, dict) and not set(cfg) - fields)
    choices({k: cfg[k] for k in ("profile", "extensions")})
    for key in ("desktop", "memory"):
        require(type(cfg.get(key, True)) is bool)
    require(
        isinstance(cfg.get("disabled", []), list)
        and all(AGENT.fullmatch(a) for a in cfg.get("disabled", []))
    )
    for key in ("adapters", "tools", "approved", "defaults", "consent", "capabilities"):
        require(isinstance(cfg.get(key, {}), dict))
        for a, v in cfg.get(key, {}).items():
            require(AGENT.fullmatch(a))
            if key in ("adapters", "tools"):
                require(isinstance(v, str) and Path(v).is_absolute() and "\0" not in v)
            elif key == "defaults":
                require(IDENT.fullmatch(v))
            elif key == "approved":
                require(isinstance(v, dict))
                for kind, pair in v.items():
                    require(
                        kind in KINDS
                        and isinstance(pair, list)
                        and len(pair) == 2
                        and IDENT.fullmatch(pair[0])
                    )
                    require(pair[1] is None or AGENT.fullmatch(pair[1]))
            else:
                allowed = KINDS if key == "capabilities" else ("unknown", "metered")
                require(isinstance(v, list) and all(x in allowed for x in v))
    validate_fit(cfg.get("fit", {}))
    for scope in ("profiles", "projects"):
        require(isinstance(cfg.get(scope, {}), dict))
        for name, layer in cfg.get(scope, {}).items():
            require(name in PROFILES if scope == "profiles" else ID.fullmatch(name))
            require(isinstance(layer, dict) and not set(layer) - {"fit", "memory"})
            require(type(layer.get("memory", True)) is bool)
            validate_fit(layer.get("fit", {}))
    return cfg


def load():
    require(STATE.resolve() == STATE.absolute() and not STATE.resolve().is_relative_to(ROOT))
    defaults()
    portable = choices(source(ROOT / "choices.json"))
    if LOCAL.exists() or LOCAL.is_symlink():
        require(LOCAL.lstat().st_nlink == 1)
        return validate(source(LOCAL))
    return portable


def effective(cfg, profile=None):
    validate(cfg)
    selected = profile or cfg["profile"]
    require(selected in PROFILES)
    result = dict(cfg, profile=selected, fit={}, memory=True)
    sources = {
        "profile": "CLI" if profile else "user" if LOCAL.exists() else "portable",
        "models": "defaults.json",
        "memory": "default",
        "fit": {},
    }
    for name, layer in (
        ("user", cfg),
        ("profile", cfg.get("profiles", {}).get(selected, {})),
        ("project", cfg.get("projects", {}).get(workspace()[0], {})),
    ):
        for model, tasks in layer.get("fit", {}).items():
            result["fit"].setdefault(model, {}).update(tasks)
            sources["fit"].setdefault(model, {}).update({k: name for k in tasks})
        if "memory" in layer:
            result["memory"] = layer["memory"]
            sources["memory"] = name
    return result, sources


def describe(cfg, profile=None):
    result, sources = effective(cfg, profile)
    policy = defaults()
    for models in policy["models"].values():
        for model, tasks in models.items():
            tasks.update(result["fit"].get(model, {}))
    return dict(
        valid=True,
        profile=result["profile"],
        memory=result["memory"],
        sources=sources,
        overrides=result["fit"],
        policy=policy,
    )


def layer(cfg, scope):
    if scope == "user":
        return cfg
    if scope == "profile":
        return cfg.setdefault("profiles", {}).setdefault(cfg["profile"], {})
    return cfg.setdefault("projects", {}).setdefault(workspace()[0], {})
