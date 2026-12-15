"""The portable policy has no executable paths. All overrides are user-local."""

import json
import math
import re
from pathlib import Path

from .core import AGENT, IDENT, KINDS, PROFILES, ROOT, STATE, choices, workspace

LEVELS = ("none", "minimal", "low", "medium", "high", "xhigh")
DEPTHS = (*LEVELS, "max")
CORE_KINDS = frozenset(("coordinator", "design", "hard", "research", "analysis", "visual", "debug"))
MODEL_MAX_EFFORT = {
    "gpt-6.3-astra": "max",
    "gpt-6.2-sol": "xhigh",
    "gpt-6-luna": "xhigh",
    "gemini-4-carbon": "high",
    "gemini-4-neon": "xhigh",
    "gemini-4-hydrogen": "xhigh",
}
QUOTA = {"soft_floor", "hard_floor", "low_eco"}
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


ROLES = {
    "planner": ("codex", "coordinator"),
    "plan_reviewer": ("antigravity", "design"),
    "deliverable_reviewer": ("antigravity", "test"),
}
ROUNDS = {"max_rounds": 5, "review_rounds": 3}
WORKFLOW = {"mode", *ROLES, *ROUNDS}


def supported_depth(model, effort, minimum):
    return (
        effort in DEPTHS
        and DEPTHS.index(minimum) <= DEPTHS.index(effort)
        <= DEPTHS.index(MODEL_MAX_EFFORT.get(model, "xhigh"))
    )


def validate_quota(value, *, complete=False, scope="user"):
    require(type(value) is dict and not value.keys() - QUOTA)
    require(not complete or value.keys() == QUOTA)
    for key, setting in value.items():
        if key == "low_eco":
            require(type(setting) is bool)
        else:
            require(type(setting) in (int, float) and 0 < setting <= 100 and math.isfinite(setting))
    if complete and value["hard_floor"] >= value["soft_floor"]:
        raise ValueError(f"invalid quota order: hard_floor >= soft_floor ({scope})")
    return value


def validate_quota_layers(base, cfg):
    user = dict(base, **validate_quota(cfg.get("quota", {})))
    for profile, profile_layer in [(None, {}), *cfg.get("profiles", {}).items()]:
        for project, project_layer in [(None, {}), *cfg.get("projects", {}).items()]:
            quota = dict(user)
            quota.update(profile_layer.get("quota", {}))
            quota.update(project_layer.get("quota", {}))
            scope = ", ".join(filter(None, (
                f"profile {profile}" if profile else "",
                f"project {project}" if project else "",
            ))) or "user"
            validate_quota(quota, complete=True, scope=scope)


def validate_workflow(value, policy, cfg=None, *, complete=False):
    require(type(value) is dict and not value.keys() - WORKFLOW)
    require(not complete or value.keys() == WORKFLOW)
    require(value.get("mode", "manual") in ("off", "manual", "complex"))
    for field, maximum in ROUNDS.items():
        n = value.get(field, 1)
        require(type(n) is int and 1 <= n <= maximum)
    for role, (agent, kind) in ROLES.items():
        if role not in value:
            continue
        spec = value[role]
        require(type(spec) is dict and spec.keys() == {"agent", "model", "effort"})
        model, effort = spec["model"], spec["effort"]
        require(spec["agent"] == agent and type(model) is str and IDENT.fullmatch(model))
        minimum = policy["tasks"][kind][1]
        builtin = policy["models"][agent].get(model)
        apex = role == "planner" and model == "gpt-6.3-astra" and effort == "max"
        require(supported_depth(model, effort, minimum) and (effort != "max" or apex))
        if builtin is not None:
            require(builtin.get(kind, 0) > 0 and effort in ("low", "medium", "high", "xhigh", "max"))
        else:
            require(cfg and cfg.get("approved", {}).get(agent, {}).get(kind) == [model, effort])
    return value


def validate_defaults(data, *, allow_legacy=False):
    base = {"profiles", "models", "tasks"}
    require(type(data) is dict and (
        data.keys() == base | {"workflow", "quota"}
        or allow_legacy and data.keys() in (base, base | {"workflow"})
    ))
    require(set(data["tasks"]) == set(KINDS) and set(data["profiles"]) == set(PROFILES))
    require(set(data["models"]) == {"codex", "antigravity"})
    for kind, task in data["tasks"].items():
        require(type(task) is list and len(task) == 3)
        preferred, minimum, label = task
        require(preferred in (DEPTHS if kind in CORE_KINDS else LEVELS))
        require(minimum in LEVELS and isinstance(label, str))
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
    if "workflow" in data:
        validate_workflow(data["workflow"], data, complete=True)
    if "quota" in data:
        validate_quota(data["quota"], complete=True, scope="defaults")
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
        "workflow",
        "quota",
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
    policy = defaults()
    validate_workflow(cfg.get("workflow", {}), policy, cfg)
    for scope in ("profiles", "projects"):
        require(isinstance(cfg.get(scope, {}), dict))
        for name, layer in cfg.get(scope, {}).items():
            require(name in PROFILES if scope == "profiles" else ID.fullmatch(name))
            require(isinstance(layer, dict) and not set(layer) - {"fit", "memory", "workflow", "quota"})
            require(type(layer.get("memory", True)) is bool)
            validate_fit(layer.get("fit", {}))
            validate_workflow(layer.get("workflow", {}), policy, cfg)
            validate_quota(layer.get("quota", {}))
    validate_quota_layers(policy["quota"], cfg)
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
    policy = defaults()
    result = dict(cfg, profile=selected, fit={}, memory=True, workflow=policy["workflow"], quota=policy["quota"])
    sources = {
        "profile": "CLI" if profile else "user" if LOCAL.exists() else "portable",
        "models": "defaults.json",
        "memory": "default",
        "fit": {},
        "workflow": dict.fromkeys(WORKFLOW, "default"),
        "quota": dict.fromkeys(QUOTA, "default"),
    }
    for name, layer in (
        ("user", cfg),
        ("profile", cfg.get("profiles", {}).get(selected, {})),
        ("project", cfg.get("projects", {}).get(workspace()[0], {})),
    ):
        for model, tasks in layer.get("fit", {}).items():
            result["fit"].setdefault(model, {}).update(tasks)
            sources["fit"].setdefault(model, {}).update({k: name for k in tasks})
        for field, value in layer.get("workflow", {}).items():
            result["workflow"][field] = dict(value) if isinstance(value, dict) else value
            sources["workflow"][field] = name
        for field, value in layer.get("quota", {}).items():
            result["quota"][field] = value
            sources["quota"][field] = name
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
        workflow=result["workflow"],
        quota=result["quota"],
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
