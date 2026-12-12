"""Transactional publication of managed text files and links, with drift checks."""

import os
import re
import tempfile
import time
from pathlib import Path

from .core import BIN, HOME, ROOT, SKILLS, STATE, command, config, read, save, write

MANIFEST = STATE / "managed.json"
BACKUPS = STATE / "backups"
RULE = re.compile(r"<!-- devctl:v5 -->.*?<!-- /devctl:v5 -->\n?", re.S)


def capture(path):
    if path.is_symlink():
        return {"link": os.readlink(path)}
    if path.exists():
        return {"body": path.read_bytes().decode(), "mode": path.stat().st_mode & 0o777}
    return None


def put(path, item):
    if path.parent.resolve().is_relative_to(ROOT):
        raise ValueError("managed path inside checkout")
    if item is None:
        path.unlink(missing_ok=True)
    elif "link" in item:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=path.parent) as directory:
            link = Path(directory) / "link"
            link.symlink_to(item["link"])
            os.replace(link, path)
    else:
        write(path, item["body"].encode(), item["mode"])


def checkpoint(paths):
    return dict(
        files={str(p): capture(Path(p)) for p in paths}, settings=config(), manifest=read(MANIFEST, {})
    )


def archive(data):
    write(BACKUPS / str(time.time_ns()), data)
    for stale in sorted(BACKUPS.iterdir())[:-5]:
        stale.unlink()


def apply(data):
    for name, item in data["files"].items():
        put(Path(name), item)
    write(MANIFEST, data["manifest"])
    save(data["settings"])


def restore(index):
    entries = sorted(BACKUPS.glob("*"), reverse=True)
    if not 1 <= index <= len(entries):
        raise ValueError("no such checkpoint")
    data = read(entries[index - 1])
    manifest = read(MANIFEST, {})
    for name, record in manifest.items():
        if capture(Path(name)) != record["after"]:
            raise ValueError("local changes; inspect diff first")
        data["files"].setdefault(name, record["before"])
    old = checkpoint(data["files"])
    try:
        apply(data)
    except Exception:
        apply(old)
        raise
    archive(old)


def drift():
    return [Path(n).name for n, r in read(MANIFEST, {}).items() if capture(Path(n)) != r["after"]]


def skill_sources(name, refresh):
    repo, selected = SKILLS[name]
    folder = STATE / "sources" / name
    folder.mkdir(parents=True, exist_ok=True)
    version = read(folder / "current.json")
    if not version or refresh:
        with tempfile.TemporaryDirectory(dir=folder) as staging:
            command(
                [
                    "git",
                    "clone",
                    "--quiet",
                    "--depth=1",
                    "--no-tags",
                    "https://github.com/" + repo + ".git",
                    staging,
                ],
                timeout=300,
            )
            command(["git", "fsck", "--strict"], cwd=staging)
            version = command(["git", "rev-parse", "HEAD"], cwd=staging).strip()
            for skill in selected:
                source = Path(staging) / "skills" / skill
                if (
                    not (source / "SKILL.md").is_file()
                    or source.is_symlink()
                    or any(p.is_symlink() for p in source.rglob("*"))
                ):
                    raise ValueError("incompatible skill package")
            if not (folder / version).exists():
                Path(staging).rename(folder / version)
        write(folder / "current.json", version)
    return {skill: folder / version / "skills" / skill for skill in selected}


def configure(cfg, *, remove=False, refresh=False, repair=False, tools=None):
    old = read(MANIFEST, {})
    desired = {}

    def link(path, target):
        desired[str(path)] = {"link": str(target)}

    if not remove:
        link(BIN / "devctl", ROOT / "devctl")
        link(HOME / ".local/bin/devctl", ROOT / "devctl")
        block = (ROOT / "templates/rules.md").read_text()
        codex = HOME / ".codex"
        custom = os.environ.get("CODEX_HOME")
        if custom:
            codex = Path(custom).expanduser().resolve()
        if not codex.is_relative_to(HOME.resolve()):
            raise ValueError("Codex home must be under the user home")
        for path in (
            codex / ("AGENTS.override.md" if (codex / "AGENTS.override.md").exists() else "AGENTS.md"),
            HOME / ".gemini/config/rules/devctl.md",
        ):
            current = capture(path)
            if current is None and repair:
                current = old.get(str(path), {}).get("after")
            current = current or {"body": "", "mode": 0o600}
            if "link" in current or current["body"].count("<!-- devctl:v5 -->") != len(
                RULE.findall(current["body"])
            ):
                raise ValueError("inspect existing rules")
            body = RULE.sub("", current["body"])
            desired[str(path)] = dict(
                current, body=body + ("\n" if body and not body.endswith("\n") else "") + block
            )
        selected = {}
        for name in cfg["extensions"]:
            if name in SKILLS:
                selected.update(skill_sources(name, refresh))
            else:
                from .tools import extension

                exe, target = extension(name, refresh)
                link(BIN / exe, target)
        selected["devctl-routing"] = ROOT / "templates"
        for skill, target in selected.items():
            for prefix in (HOME / ".agents/skills", HOME / ".gemini/config/skills"):
                link(prefix / skill, target)
        if tools is None:
            tools = cfg.get("tools", {})
        cfg["tools"] = {name: str(path) for name, path in tools.items()}
        for name, path in tools.items():
            link(BIN / name, path)
    new, changes = {}, {}
    for name in sorted(set(old) | set(desired)):
        path = Path(name)
        current = capture(path)
        prior = old.get(name)
        if prior and current != prior["after"] and not (repair and current is None):
            raise ValueError("managed file drift; inspect diff")
        if not prior and current and "link" in desired[name]:
            if current == desired[name]:
                continue
            raise ValueError("existing unmanaged entry: " + path.name)
        before = prior["before"] if prior else current
        after = desired.get(name, before)
        if name in desired:
            new[name] = dict(before=before, after=after)
        if after != current:
            changes[name] = after
    if not changes and cfg == config() and new == old:
        return
    before = checkpoint(set(new) | set(old))
    write(STATE / "transaction.json", before)
    try:
        for name, item in changes.items():
            put(Path(name), item)
        write(MANIFEST, new)
        save(cfg)
        if drift():
            raise ValueError("verification failed")
    except Exception:
        apply(before)
        raise
    finally:
        if read(MANIFEST, {}) == old and not drift():
            (STATE / "transaction.json").unlink(missing_ok=True)
    archive(before)
    (STATE / "transaction.json").unlink(missing_ok=True)
