"""Local, owner-only storage. Public choices have a separate, closed schema."""

import fcntl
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
KINDS = ("coordinator", "design", "hard", "code", "debug", "trivial", "search", "docs", "test")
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


def write(path, value, mode=0o600):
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
            os.fsync(f.fileno())
            os.fchmod(f.fileno(), mode)
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


@contextmanager
def locked(name="controller"):
    if STATE.is_symlink() or STATE.resolve().is_relative_to(ROOT):
        raise ValueError("unsafe state directory")
    STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    STATE.chmod(0o700)
    with (STATE / (name + ".lock")).open("a") as f:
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
    return read(STATE / "settings.json", choices(read(ROOT / "choices.json")))


def save(cfg):
    choices({k: cfg[k] for k in ("profile", "extensions")})
    write(STATE / "settings.json", cfg)


def now():
    return int(time.time())
