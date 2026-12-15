"""Local, owner-only storage. Public choices have a separate, closed schema."""

import fcntl
import hashlib
import json
import os
import re
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOME = Path.home()
STATE = HOME / ".local/state/devctl"
BIN = HOME / ".local/share/devctl/bin"
PROFILES = ("balanced", "eco", "quality", "fast", "original")
SKILLS = {
    "ponytail": ("DietrichGebert/ponytail", ["ponytail"]),
    "superpowers": ("obra/superpowers", ["systematic-debugging", "verification-before-completion"]),
    "ecc": ("affaan-m/ECC", ["strategic-compact", "iterative-retrieval", "cost-aware-llm-pipeline"]),
}
PACKAGES = {"context7": ("ctx7", "ctx7"), "playwright": ("@playwright/cli", "playwright-cli")}
EXT = (*SKILLS, *PACKAGES, "rtk")
KINDS = (
    "coordinator",
    "design",
    "hard",
    "code",
    "debug",
    "trivial",
    "search",
    "docs",
    "test",
    "write",
    "rewrite",
    "summary",
    "analysis",
    "research",
    "visual",
    "extract",
)
IDENT = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._:/+-]{0,119}")
AGENT = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,47}")


def run(args, data=None, timeout=20, cwd=None, env=None):
    return subprocess.run(
        args,
        input=data,
        capture_output=True,
        text=True,
        timeout=timeout,
        cwd=cwd,
        env=env,
        errors="replace",
    )


def command(args, data=None, **kwargs):
    result = run(args, data, **kwargs)
    if result.returncode:
        raise ValueError("command failed: " + Path(args[0]).name)
    return result.stdout


def read(path, default=None):
    return json.loads(path.read_text()) if path.exists() else default


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write(path, value, mode=0o600, *, verify=None, committed=None):
    if path.is_symlink():
        raise ValueError("refusing symlink")
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if not isinstance(value, bytes):
        value = (
            json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
        ).encode()
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(value)
            f.flush()
            os.fchmod(f.fileno(), mode)
            os.fsync(f.fileno())
        if verify is not None:
            verify()
        os.replace(tmp, path)
        if committed is not None:
            committed()
        sync_directory(path.parent)
    finally:
        Path(tmp).unlink(missing_ok=True)


@contextmanager
def locked(name="controller"):
    if STATE.resolve() != STATE.absolute() or STATE.resolve().is_relative_to(ROOT):
        raise ValueError("unsafe state directory")
    STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    STATE.chmod(0o700)
    path = STATE / (name + ".lock")
    if path.is_symlink():
        raise ValueError("unsafe lock")
    with path.open("a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def choices(obj):
    if (
        not isinstance(obj, dict)
        or set(obj) != {"profile", "extensions"}
        or obj["profile"] not in PROFILES
        or type(obj["extensions"]) is not list
        or any(x not in EXT for x in obj["extensions"])
        or len(set(obj["extensions"])) != len(obj["extensions"])
    ):
        raise ValueError("invalid portable choices")
    return {"profile": obj["profile"], "extensions": sorted(obj["extensions"])}


def config():
    from .settings import load

    return load()


def save(cfg):
    from .settings import validate

    validate(cfg)
    write(STATE / "settings.json", cfg)


def now():
    return int(time.time())


def fingerprint(value):
    return hashlib.sha256(value.encode()).hexdigest()[:16]


def workspace():
    try:
        root = command(["git", "rev-parse", "--show-toplevel"]).strip()
        common = command(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"]).strip()
        return fingerprint(str(Path(common).resolve())), root
    except (ValueError, OSError, subprocess.SubprocessError):
        return fingerprint(str(Path.cwd())), str(Path.cwd())


def branch_key():
    project, root = workspace()
    try:
        branch = run(["git", "symbolic-ref", "-q", "HEAD"]).stdout.strip()
        if not branch:
            branch = command(["git", "rev-parse", "HEAD"]).strip()
    except (ValueError, OSError, subprocess.SubprocessError):
        branch = "local"
    return fingerprint(project + root + branch)
