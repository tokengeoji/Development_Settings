"""Closed contracts for planning, review and execution evidence."""

import hashlib
import json
import math
import re
import unicodedata

from .core import KINDS
from .privacy import BLOCK
from .settings import unique

RULE = (
    "Only optional improvements belong in improvements. Put every required change in corrections "
    "with an ID, target, issue and required change. Approval requires zero corrections. Rejection "
    "requires at least one correction."
)
PATH = re.compile(r"[\w-][\w.-]*(?:/[\w-][\w.-]*)*", re.UNICODE)
ID = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,31}")
RUN = re.compile(r"[a-f0-9]{16}")
PRIVATE = re.compile(
    r"(?i)(?:^|/)(?:\.env[^/]*|id_(?:rsa|ed25519|ecdsa|dsa)(?:\.[^/]*)?|"
    r"(?:auth|oauth_creds|credentials?)\.json|"
    r"[^/]*(?:secret|credential)[^/]*\.(?:json|ya?ml|toml|env|ini)|"
    r"[^/]+\.(?:pem|key|p12|pfx))$"
)
SENSITIVE = re.compile(
    r"(?i)(?:gh[pousr]_|github_pat_|sk-|AIza|xox[baprs]-|AKIA|eyJ|ya29\.)[\w.-]{12,}|"
    r"""\b(?:authorization|cookie|credentials?|session[_ ]id|passphrase)["']?\s*[:=]\s*"""
    r"""["']?[A-Za-z0-9+_./=-]{6,}|"""
    r"(?:\b(?:password|passphrase|api.?key|access.?token)\b|인증키|토큰)\s+(?:is|was)\s+\S+"
)
ABSOLUTE = re.compile(
    r"""(?i)(?:^|[\s`'"(=:\[])(?:/(?:home|users|root|etc|var|opt|usr|tmp|mnt|private)/|[a-z]:[\\/])"""
)


class Invalid(ValueError):
    """A provider response fails the workflow contract."""


class Withheld(Invalid):
    """A required value cannot cross the workflow data boundary."""


def require(condition):
    if not condition:
        raise Invalid("invalid workflow data")


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def normalize(value):
    return unicodedata.normalize("NFKC", value.replace("\r\n", "\n")).strip()


def normalized_data(value):
    if isinstance(value, dict):
        return {key: normalized_data(entry) for key, entry in value.items()}
    if isinstance(value, list):
        return [normalized_data(entry) for entry in value]
    if isinstance(value, str):
        return normalize(value)
    return value


def safe(value):
    value = normalize(value)
    return not (
        BLOCK.search(value) or SENSITIVE.search(value) or ABSOLUTE.search(value)
        or any(unicodedata.category(c).startswith("C") and c not in "\n\t" for c in value)
    )


def path(value):
    require(isinstance(value, str) and len(value.encode()) <= 512)
    if PRIVATE.search(value) or not safe(value):
        raise Withheld("workflow path withheld")
    require(PATH.fullmatch(value))
    return value


def decode(raw):
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8", errors="strict")

    def constant(_):
        raise Invalid("invalid JSON constant")

    try:
        data = json.loads(raw, object_pairs_hook=unique, parse_constant=constant)
    except (ValueError, RecursionError) as error:
        raise Invalid("invalid workflow JSON") from error

    def depth(value, level):
        require(level <= 32 and (not isinstance(value, float) or math.isfinite(value)))
        if isinstance(value, dict):
            for item in value.values():
                depth(item, level + 1)
        elif isinstance(value, list):
            for item in value:
                depth(item, level + 1)

    depth(data, 0)
    return data


def string(limit=500):
    return dict(type="string", minLength=1, maxLength=limit)


def array(items, limit):
    return dict(type="array", items=items, maxItems=limit)


def obj(**fields):
    return dict(type="object", properties=fields, required=list(fields), additionalProperties=False)


def enum(*values):
    return dict(type="string", enum=list(values))


PLAN = obj(
    goal=string(),
    scope=obj(include=array(string(), 24), exclude=array(string(), 24)),
    changes=array(obj(path=string(512), operation=enum("create", "modify", "delete"), summary=string()), 100),
    tasks=array(obj(id=string(32), kind=enum(*(k for k in KINDS if k != "coordinator")),
                    objective=string(), paths=array(string(512), 100), readonly={"type": "boolean"},
                    depends_on=array(string(32), 12), criteria=array(string(32), 40)), 12),
    risks=array(string(), 24), acceptance=array(obj(id=string(32), check=string()), 40),
    responses=array(obj(id=string(32), disposition=enum("addressed", "disagree"), location=string(),
                        explanation=string()), 24),
    ready={"type": "boolean"}, questions=array(string(), 12),
)


def review_contract(rejection):
    return dict(obj(
        strengths=array(string(), 24), improvements=array(string(), 24),
        corrections=array(obj(id=string(32), target=string(), issue=string(), required_change=string()), 24),
        verdict=enum("approved", rejection),
    ), description=RULE)


FEEDBACK = review_contract("needs_revision")
REVIEW = review_contract("needs_followup")
COUNTS = obj(total={"type": "integer"}, failed={"type": "integer"})
EVIDENCE = obj(
    summary=string(), changed_paths=array(string(512), 100),
    criteria=array(obj(id=string(32), status=enum("passed", "failed", "not_run", "unknown"),
                       command_label=string(), counts={"type": "nullable", "item": COUNTS},
                       exit_code={"type": "nullable", "item": {"type": "integer"}}), 40),
)


def validate(value, spec):
    kind = spec["type"]
    if kind == "object":
        require(type(value) is dict and set(value) == set(spec["required"]))
        for key, rule in spec["properties"].items():
            validate(value[key], rule)
    elif kind == "array":
        require(type(value) is list and len(value) <= spec["maxItems"])
        for item in value:
            validate(item, spec["items"])
    elif kind == "string":
        require(type(value) is str and value.strip() and len(value) <= spec.get("maxLength", 500))
        require(len(value.encode("utf-8")) <= 4 * spec.get("maxLength", 500))
        if not safe(value):
            raise Withheld("workflow data withheld")
        require("enum" not in spec or value in spec["enum"])
    elif kind == "nullable":
        if value is not None:
            validate(value, spec["item"])
    else:
        require(type(value) is {"boolean": bool, "integer": int}[kind])


def ids(values):
    require(all(ID.fullmatch(x) for x in values) and len(set(values)) == len(values))
    return set(values)


def plan(value, *, previous=(), allowed=None, readonly=False, delete=False):
    validate(value, PLAN)
    require(len(canonical(value)) <= 32768)
    require(ids([x["id"] for x in value["responses"]]) == set(previous))
    tasks = {t["id"]: t for t in value["tasks"]}
    ids([t["id"] for t in value["tasks"]])
    criteria = ids([c["id"] for c in value["acceptance"]])
    changes = {path(c["path"]): c["operation"] for c in value["changes"]}
    require(len(changes) == len(value["changes"]))
    require((delete or "delete" not in changes.values()) and (allowed is None or changes.keys() <= allowed))
    if not value["ready"]:
        require(value["questions"])
    else:
        require(tasks and criteria and not value["questions"])
    ancestors = {}

    def visit(key, pending):
        require(key in tasks and key not in pending)
        if key not in ancestors:
            parents = ids(tasks[key]["depends_on"])
            inherited = set()
            for parent in parents:
                inherited.update(visit(parent, pending | {key}))
            ancestors[key] = parents | inherited
        return ancestors[key]

    writes = set()
    owners = {}
    for key, task in tasks.items():
        visit(key, set())
        paths = {path(p) for p in task["paths"]}
        require(len(paths) == len(task["paths"]) and (allowed is None or paths <= allowed))
        if not task["readonly"]:
            require(not readonly and paths and paths <= changes.keys())
            writes.update(paths)
        checks = ids(task["criteria"])
        require(checks and checks <= criteria)
        for check in checks:
            owners.setdefault(check, []).append(key)
    require(writes == changes.keys() and (not value["ready"] or owners.keys() == criteria))
    for keys in owners.values():
        require(set(keys[:-1]) <= ancestors[keys[-1]])
    return value


def review(value, final=False):
    validate(value, REVIEW if final else FEEDBACK)
    require(len(canonical(value)) <= 12288)
    ids([item["id"] for item in value["corrections"]])
    require((value["verdict"] == "approved") == (not value["corrections"]))
    return value


def evidence(value, task):
    validate(value, EVIDENCE)
    require(len(canonical(value)) <= 8192)
    paths = [path(p) for p in value["changed_paths"]]
    require(len(set(paths)) == len(paths) and set(paths) <= set(task["paths"]))
    require(not task["readonly"] or not paths)
    require(ids([c["id"] for c in value["criteria"]]) <= set(task["criteria"]))
    for check in value["criteria"]:
        counts, code = check["counts"], check["exit_code"]
        require(counts is None or 0 <= counts["failed"] <= counts["total"])
        require(code is None or 0 <= code <= 255)
        if check["status"] == "passed":
            require(counts and counts["total"] > 0 and counts["failed"] == 0 and code == 0)
        if check["status"] == "failed":
            require(counts and (counts["failed"] > 0 or code not in (None, 0)))
    return value
