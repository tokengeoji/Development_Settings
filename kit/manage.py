"""Transactional publication of managed text files and links, with drift checks."""

import json
import os
import re
import shlex
import stat
import sys
import tempfile
import time
from pathlib import Path

from . import shell_rc
from .codex_config import VALUES as CODEX_ALLOW_ALL
from .codex_config import merge as merge_codex_config
from .codex_config import parse as parse_codex_top
from .core import BIN, HOME, ROOT, SKILLS, STATE, command, config, read, sync_directory, write

MANIFEST = STATE / "managed.json"
BACKUPS = STATE / "backups"
RULE = re.compile(r"<!-- devctl:v5 -->.*?<!-- /devctl:v5 -->(?:\r?\n)?", re.S)
HOOKS = HOME / ".gemini/config/hooks.json"
GROUP = "devctl-v5"
AGY_SETTINGS = HOME / ".gemini/antigravity-cli/settings.json"
CLAUDE_SETTINGS = HOME / ".claude/settings.json"
AGY_ALLOW_ALL = {
    "agentMode": "auto",
    "toolPermission": "always-proceed",
    "allowNonWorkspaceAccess": True,
    "artifactReviewPolicy": "always-proceed",
    "enableTerminalSandbox": False,
}
CLAUDE_ALLOW_ALL = {
    "permissions": {"defaultMode": "bypassPermissions"},
    "skipDangerousModePermissionPrompt": True,
    "enableAllProjectMcpServers": True,
}
CLAUDE_TOP_KEYS = tuple(k for k in CLAUDE_ALLOW_ALL if k != "permissions")
INDICATORS = ("context", "quota", "reset")
AGY_KEYS = (*AGY_ALLOW_ALL, "usageIndicators")
JOURNAL = STATE / "transaction.json"
SETTINGS = STATE / "settings.json"
BUILTIN_SKILLS = {
    "devctl-routing": "templates",
    "bw-spec-sheet": "skills/bw-spec-sheet",
}


def codex_home():
    codex = HOME / ".codex"
    custom = os.environ.get("CODEX_HOME")
    if custom:
        codex = Path(custom).expanduser()
    try:
        resolved = codex.resolve()
    except (OSError, RuntimeError):
        raise ValueError("unsafe Codex home") from None
    if not resolved.is_relative_to(HOME.resolve()):
        raise ValueError("Codex home must be under the user home")
    return resolved


def codex_config():
    return codex_home() / "config.toml"


AGY_OMITEMPTY_DEFAULTS = {
    "agentMode": "auto",
    "enableTerminalSandbox": False,
}


def _agy_effective(data):
    return {
        k: (AGY_OMITEMPTY_DEFAULTS[k] if k not in data and k in AGY_OMITEMPTY_DEFAULTS else data.get(k))
        for k in AGY_ALLOW_ALL
    }


def _json_obj(path, item):
    from .settings import unique

    if item is None:
        return {}
    if "body" not in item or (path.parent.exists() and path.parent.resolve() != path.parent):
        raise ValueError("unsafe settings path")
    obj = json.loads(item["body"], object_pairs_hook=unique)
    if not isinstance(obj, dict):
        raise ValueError("invalid " + path.name)
    return obj


def indicators(data):
    if "usageIndicators" not in data:
        return []
    value = data["usageIndicators"]
    if (not isinstance(value, list) or any(not isinstance(entry, str) for entry in value)
            or len(set(value)) != len(value)):
        raise ValueError("invalid Antigravity usageIndicators")
    return value


def owns_indicators(record):
    return "usageIndicators" in (record or {}).get("managed_keys", ())


def merge_agy_settings(current, target, *, display=False):
    cur = _json_obj(AGY_SETTINGS, current)
    want = _json_obj(AGY_SETTINGS, target)
    data = dict(cur)
    for key in AGY_ALLOW_ALL:
        if key in want:
            data[key] = want[key]
        else:
            data.pop(key, None)
    if display:
        actual, expected = indicators(cur), indicators(want)
        retained = [key for key in expected if key in INDICATORS or key in actual]
        retained.extend(key for key in actual if key not in INDICATORS and key not in retained)
        if retained or "usageIndicators" in want:
            data["usageIndicators"] = retained
        else:
            data.pop("usageIndicators", None)
    if target is None and not data:
        return None
    if data == cur:
        return current
    return dict(mode=(current or target)["mode"], body=json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def merge_claude_settings(current, target):
    cur = _json_obj(CLAUDE_SETTINGS, current)
    want = _json_obj(CLAUDE_SETTINGS, target)
    data = json.loads(json.dumps(cur))
    want_perms = want.get("permissions")
    cur_perms = data.get("permissions")
    if isinstance(want_perms, dict) and "defaultMode" in want_perms:
        if cur_perms is None:
            cur_perms = {}
            data["permissions"] = cur_perms
        if not isinstance(cur_perms, dict):
            raise ValueError("invalid claude permissions")
        cur_perms["defaultMode"] = want_perms["defaultMode"]
    elif isinstance(cur_perms, dict):
        cur_perms.pop("defaultMode", None)
        if not cur_perms and not isinstance(want_perms, dict):
            data.pop("permissions", None)
    for key in CLAUDE_TOP_KEYS:
        if key in want:
            data[key] = want[key]
        else:
            data.pop(key, None)
    if target is None and not data:
        return None
    if data == cur:
        return current
    return dict(mode=(current or target)["mode"], body=json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def permissions_status():
    agy_item = capture(AGY_SETTINGS)
    claude_item = capture(CLAUDE_SETTINGS)
    codex_path = codex_config()
    codex_item = capture(codex_path)

    def _safe_json(path, item):
        try:
            return _json_obj(path, item), None
        except (ValueError, OSError) as exc:
            return {}, str(exc)

    agy_data, agy_err = _safe_json(AGY_SETTINGS, agy_item)
    claude_data, claude_err = _safe_json(CLAUDE_SETTINGS, claude_item)
    try:
        codex_data, codex_err = parse_codex_top(codex_item), None
    except (ValueError, OSError) as exc:
        codex_data, codex_err = {}, str(exc)

    agy_eff = _agy_effective(agy_data)
    claude_perms = (
        claude_data.get("permissions") if isinstance(claude_data.get("permissions"), dict) else {}
    )
    return {
        "agy": {
            "path": str(AGY_SETTINGS),
            "exists": agy_item is not None,
            "allow_all": not agy_err
            and agy_item is not None
            and all(agy_eff.get(k) == v for k, v in AGY_ALLOW_ALL.items()),
            "keys": agy_eff,
            **({"error": agy_err} if agy_err else {}),
        },
        "claude": {
            "path": str(CLAUDE_SETTINGS),
            "exists": claude_item is not None,
            "allow_all": not claude_err
            and claude_perms.get("defaultMode") == CLAUDE_ALLOW_ALL["permissions"]["defaultMode"]
            and all(claude_data.get(k) == CLAUDE_ALLOW_ALL[k] for k in CLAUDE_TOP_KEYS),
            "keys": {
                "permissions.defaultMode": claude_perms.get("defaultMode"),
                **{k: claude_data.get(k) for k in CLAUDE_TOP_KEYS},
            },
            **({"error": claude_err} if claude_err else {}),
        },
        "codex": {
            "path": str(codex_path),
            "exists": codex_item is not None,
            "allow_all": not codex_err
            and all(codex_data.get(k) == v for k, v in CODEX_ALLOW_ALL.items()),
            "keys": {k: codex_data.get(k) for k in CODEX_ALLOW_ALL},
            **({"error": codex_err} if codex_err else {}),
        },
    }


def launch_status():
    entries = {}
    manifest = read(MANIFEST, {})
    try:
        paths = shell_rc.targets()
    except ValueError:
        paths = [HOME.resolve() / ".bashrc"]
        entries["zsh"] = {"status": "unknown_zdotdir"}
    for path in paths:
        shell = path.name[1:-2]
        try:
            raw = raw_capture(path)
            rc = projection(path, raw)
            record = manifest.get(str(path))
            status = "managed" if record and matches(str(path), rc, record["after"], record) and rc["block"] else "absent"
            if rc["block"] and status != "managed":
                status = "unmanaged"
            before, _, after = shell_rc.split(raw[0]) if raw else (b"", b"", b"")
            conflict = bool(re.search(
                rb"(?m)^\s*(?:alias\s+agy=|function\s+agy\b|agy\s*\(\s*\))",
                before + after,
            ))
            entries[shell] = dict(status=status, suspected_conflict=conflict)
        except (OSError, ValueError):
            entries[shell] = {"status": "unsafe_or_modified"}
    return dict(
        agy="interactive_tty_default",
        codex="native_settings",
        claude="native_settings",
        startup=entries,
        bash_login_source="unknown" if any(
            (HOME / name).is_file() for name in (".bash_profile", ".bash_login")
        ) else "profile_dependent",
        current_shell="unknown",
        fresh_shell_required=True,
    )


def usage_status():
    try:
        data = _json_obj(AGY_SETTINGS, capture(AGY_SETTINGS))
        value = indicators(data)
    except (OSError, ValueError):
        return {"indicators": "invalid", "runtime": "unverified"}
    return dict(
        indicators=("configured" if set(INDICATORS) <= set(value) else
                    "partial" if "usageIndicators" in data else "absent"),
        status_line_override=bool(data.get("statusLine")),
        runtime="unverified",
    )


def native_hooks():
    cmd = shlex.join([sys.executable, "-EsB", str(ROOT / "devctl"), "agy", "hook"])
    handler = dict(type="command", command="exec " + cmd, timeout=120)
    return dict(
        SessionStart=[handler],
        PreInvocation=[handler],
        PreToolUse=[dict(matcher="*", hooks=[dict(handler, timeout=5)])],
    )


def groups(item):
    from .settings import unique

    if item is None:
        return {}
    if "body" not in item or HOOKS.parent.resolve() != HOOKS.parent:
        raise ValueError("unsafe hooks path")
    obj = json.loads(item["body"], object_pairs_hook=unique)
    if not isinstance(obj, dict):
        raise ValueError("invalid hooks.json")
    return obj


def merge_hooks(current, target):
    # Orca and the owner may independently add or update other groups.
    data = groups(current)
    data.pop(GROUP, None)
    wanted = groups(target)
    if GROUP in wanted:
        data[GROUP] = wanted[GROUP]
    if data == wanted and (not target or not current or target["mode"] == current["mode"]):
        return target
    if data == groups(current):
        return current
    return dict(mode=(current or target)["mode"], body=json.dumps(data, indent=2) + "\n")


def matches(name, current, expected, record=None):
    if shell_rc.is_rc(Path(name)):
        return shell_rc.matches(current, expected)
    if name == str(HOOKS):
        return groups(current).get(GROUP) == groups(expected).get(GROUP)
    if name == str(AGY_SETTINGS):
        actual = _json_obj(AGY_SETTINGS, current)
        wanted = _json_obj(AGY_SETTINGS, expected)
        if owns_indicators(record):
            if set(INDICATORS).intersection(indicators(actual)) != set(INDICATORS).intersection(
                indicators(wanted)
            ):
                return False
        return _agy_effective(actual) == _agy_effective(wanted)
    if name == str(CLAUDE_SETTINGS):
        cur = _json_obj(CLAUDE_SETTINGS, current)
        exp = _json_obj(CLAUDE_SETTINGS, expected)
        cur_p = cur.get("permissions") if isinstance(cur.get("permissions"), dict) else {}
        exp_p = exp.get("permissions") if isinstance(exp.get("permissions"), dict) else {}
        return cur_p.get("defaultMode") == exp_p.get("defaultMode") and all(
            cur.get(k) == exp.get(k) for k in CLAUDE_TOP_KEYS
        )
    if name == str(codex_config()):
        return parse_codex_top(current) == parse_codex_top(expected)
    return current == expected


def raw_capture(path):
    if shell_rc.is_rc(path):
        return shell_rc.capture(path)
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if path.is_symlink():
        item = {"link": os.readlink(path)}
    elif stat.S_ISREG(info.st_mode):
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            if shell_rc.identity(os.fstat(stream.fileno())) != shell_rc.identity(info):
                raise ValueError("concurrent configuration change")
            item = {"body": stream.read().decode(), "mode": stat.S_IMODE(info.st_mode)}
    else:
        raise ValueError("unsafe managed file")
    stamp = shell_rc.identity(info)
    if stamp != shell_rc.identity(path.lstat()):
        raise ValueError("concurrent configuration change")
    return item, stamp


def projection(path, raw, record=None):
    if shell_rc.is_rc(path):
        return shell_rc.project(raw, record)
    return raw[0] if raw is not None else None


def capture(path):
    return projection(path, raw_capture(path))


def put(path, item, raw, current, committed=lambda: None):
    if shell_rc.is_rc(path):
        return shell_rc.put(path, raw, item, current, committed)
    if path.parent.resolve().is_relative_to(ROOT):
        raise ValueError("managed path inside checkout")

    def verify():
        if raw_capture(path) != raw:
            raise ValueError("concurrent configuration change")

    verify()
    if item is None:
        path.unlink(missing_ok=True)
        committed()
        if raw is not None:
            sync_directory(path.parent)
    elif "link" in item:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=path.parent) as directory:
            link = Path(directory) / "link"
            link.symlink_to(item["link"])
            verify()
            os.replace(link, path)
            committed()
            sync_directory(path.parent)
    else:
        write(path, item["body"].encode(), item["mode"], verify=verify, committed=committed)


def checkpoint(paths, *, images=None, manifest=None):
    manifest = read(MANIFEST, {}) if manifest is None else manifest
    for name, record in manifest.items():
        if shell_rc.is_rc(Path(name)):
            shell_rc.validate(record["before"])
            shell_rc.validate(record["after"])
    return dict(
        schema_version=2,
        files={
            str(p): projection(Path(p), images[str(p)] if images is not None else raw_capture(Path(p)),
                               manifest.get(str(p), {}).get("after"))
            for p in paths
        },
        settings=config(),
        manifest=manifest,
    )


def archive(data):
    write(BACKUPS / str(time.time_ns()), data)
    for stale in sorted(BACKUPS.iterdir())[:-5]:
        stale.unlink()


def merged(name, current, target, *, display=False):
    if name == str(HOOKS):
        return merge_hooks(current, target)
    if name == str(AGY_SETTINGS):
        return merge_agy_settings(current, target, display=display)
    if name == str(CLAUDE_SETTINGS):
        return merge_claude_settings(current, target)
    if name == str(codex_config()):
        return merge_codex_config(current, target)
    return target


def json_item(data, source=None):
    return dict(body=json.dumps(data, indent=2, ensure_ascii=False) + "\n",
                mode=(source or {}).get("mode", 0o600))


def with_indicators(target, source):
    value = _json_obj(AGY_SETTINGS, target)
    origin = _json_obj(AGY_SETTINGS, source)
    if "usageIndicators" in origin:
        value["usageIndicators"] = indicators(origin)
    else:
        value.pop("usageIndicators", None)
    return json_item(value, target or source) if value or target is not None else None


def apply(data):
    """Recover an interrupted transaction, including checkpoints used by v5."""
    if "transaction_version" not in data:
        manifest = read(MANIFEST, {})
        plans = []
        for name, target in data["files"].items():
            path = Path(name)
            raw = raw_capture(path)
            record = manifest.get(name, {})
            current = projection(path, raw, record.get("after"))
            display = data.get("schema_version") == 2
            if name == str(AGY_SETTINGS) and not display and owns_indicators(record):
                target = with_indicators(target, record["before"])
                display = True
            policy = {"managed_keys": AGY_KEYS} if name == str(AGY_SETTINGS) and display else record
            if matches(name, current, target, policy):
                continue
            if not record or not matches(name, current, record["after"], record):
                raise ValueError("legacy configuration recovery needs review")
            expected = merged(name, current, target, display=display)
            plans.append((path, expected, raw, current, target, policy))
        for path, expected, raw, current, target, policy in reversed(plans):
            put(path, expected, raw, current)
            if not matches(str(path), capture(path), target, policy):
                raise ValueError("legacy configuration recovery verification failed")
        write(MANIFEST, data["manifest"])
        from .core import save

        save(data["settings"])
        return

    before = data["before"]
    applied = data["applied"]
    pending = data["pending"]
    if pending is not None and pending not in applied:
        applied = [*applied, pending]
    for name in reversed(applied):
        path = Path(name)
        raw = raw_capture(path)
        target = before["files"][name]
        after = data["after"][name]
        current = projection(path, raw, after)
        display = name == str(AGY_SETTINGS)
        compare = {"managed_keys": AGY_KEYS} if display else None
        if matches(name, current, target, compare):
            continue
        if not matches(name, current, after, compare):
            raise ValueError("configuration recovery needs review")
        put(path, merged(name, current, target, display=display), raw, current)
        if not matches(name, capture(path), target, compare):
            raise ValueError("configuration recovery verification failed")


def transaction(before, images, changes, manifest, cfg, verify):
    from .settings import validate

    validate(cfg)
    archived = dict(before, files=dict(before["files"]))
    for path, wanted in ((MANIFEST, manifest), (SETTINGS, cfg)):
        name = str(path)
        raw = images[name]
        if raw_capture(path) != raw:
            raise ValueError("concurrent configuration change")
        old = projection(path, raw)
        if (path == SETTINGS and cfg == before["settings"]) or (
            path == MANIFEST and manifest == before["manifest"]
        ):
            continue
        # Keep the file representation for recovery, including original absence.
        before["files"][name] = old
        changes[name] = dict(
            mode=0o600,
            body=json.dumps(wanted, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n",
        )
    if not changes:
        return
    record = dict(transaction_version=1, before=before, after=changes, applied=[], pending=None)
    write(JOURNAL, record)
    try:
        for name, item in changes.items():
            record["pending"] = name
            write(JOURNAL, record)
            put(Path(name), item, images[name], before["files"][name],
                committed=lambda: record["applied"].append(name))
            record["pending"] = None
            write(JOURNAL, record)
        verify()
        for name, expected in changes.items():
            policy = {"managed_keys": AGY_KEYS} if name == str(AGY_SETTINGS) else None
            if not matches(name, capture(Path(name)), expected, policy):
                raise ValueError("configuration verification failed")
        archive(archived)
    except Exception:
        record["pending"] = None
        write(JOURNAL, record)
        apply(record)
        clear_journal()
        raise
    clear_journal()


def clear_journal():
    JOURNAL.unlink()
    sync_directory(JOURNAL.parent)


def restore(index):
    entries = sorted(BACKUPS.glob("*"), reverse=True)
    if not 1 <= index <= len(entries):
        raise ValueError("no such checkpoint")
    data = read(entries[index - 1])
    images = {str(path): raw_capture(path) for path in (MANIFEST, SETTINGS)}
    original_manifest = projection(MANIFEST, images[str(MANIFEST)])
    manifest = json.loads(original_manifest["body"]) if original_manifest else {}
    targets = dict(data["files"])
    for name, record in manifest.items():
        targets.setdefault(name, record["before"])
    images.update({name: raw_capture(Path(name)) for name in targets})
    old = checkpoint(targets, images=images, manifest=manifest)
    for name, record in manifest.items():
        if not matches(name, old["files"][name], record["after"], record):
            raise ValueError("local changes; inspect diff first")
    changes = {}
    for name, target in targets.items():
        current = old["files"][name]
        display = False
        if name == str(AGY_SETTINGS):
            record = manifest.get(name)
            display = data.get("schema_version") == 2 or owns_indicators(record)
            if data.get("schema_version") != 2 and owns_indicators(record):
                target = with_indicators(target, record["before"])
        expected = merged(name, current, target, display=display)
        if shell_rc.is_rc(Path(name)):
            if shell_rc.compose(images[name], target, current) != (
                images[name][0] if images[name] is not None else None
            ):
                changes[name] = target
        elif expected != current:
            changes[name] = expected
    transaction(old, images, changes, data["manifest"], data["settings"], verify_manifest)


def drift():
    changed = []
    for name, record in read(MANIFEST, {}).items():
        try:
            if matches(name, capture(Path(name)), record["after"], record):
                continue
        except (ValueError, OSError):
            pass
        changed.append(Path(name).name)
    return changed


def verify_manifest():
    if drift():
        raise ValueError("verification failed")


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
    images = {str(path): raw_capture(path) for path in (MANIFEST, SETTINGS)}
    original_manifest = projection(MANIFEST, images[str(MANIFEST)])
    old = json.loads(original_manifest["body"]) if original_manifest else {}
    desired = {}
    recreated = []

    def current_at(path):
        name = str(path)
        if name not in images:
            images[name] = raw_capture(path)
        return projection(path, images[name], old.get(name, {}).get("after"))

    def link(path, target):
        desired[str(path)] = {"link": str(target)}

    if not remove:
        original = current_at(HOOKS)
        if GROUP in groups(original) and str(HOOKS) not in old:
            raise ValueError("unmanaged devctl hook group")
        desired[str(HOOKS)] = merge_hooks(
            original, dict(body=json.dumps({GROUP: native_hooks()}, indent=2) + "\n", mode=0o600)
        )
        agy_settings = current_at(AGY_SETTINGS)
        agy_data = _json_obj(AGY_SETTINGS, agy_settings)
        used = indicators(agy_data)
        wanted = agy_data if _agy_effective(agy_data) == AGY_ALLOW_ALL else dict(agy_data, **AGY_ALLOW_ALL)
        wanted = dict(wanted, usageIndicators=used + [key for key in INDICATORS if key not in used])
        desired[str(AGY_SETTINGS)] = merge_agy_settings(
            agy_settings, json_item(wanted, agy_settings), display=True
        )
        for path in shell_rc.targets():
            current = current_at(path)
            if current["block"] and str(path) not in old:
                raise ValueError("unmanaged shell startup block")
            if repair and not current["exists"] and str(path) in old:
                recreated.append(path.name)
            desired[str(path)] = shell_rc.desired(images[str(path)], current)
        desired[str(CLAUDE_SETTINGS)] = merge_claude_settings(
            current_at(CLAUDE_SETTINGS),
            dict(body=json.dumps(CLAUDE_ALLOW_ALL, indent=2) + "\n", mode=0o600),
        )
        codex = codex_home()
        codex_cfg = codex / "config.toml"
        desired[str(codex_cfg)] = merge_codex_config(
            current_at(codex_cfg),
            dict(
                body="\n".join(f"{k} = {json.dumps(v)}" for k, v in CODEX_ALLOW_ALL.items()) + "\n",
                mode=0o600,
            ),
        )
        link(BIN / "devctl", ROOT / "devctl")
        link(HOME / ".local/bin/devctl", ROOT / "devctl")
        codex_rules = codex / (
            "AGENTS.override.md" if (codex / "AGENTS.override.md").exists() else "AGENTS.md"
        )
        rules_paths = {
            codex_rules: "rules.md",
            HOME / ".claude/CLAUDE.md": "rules.md",
            HOME / ".gemini/config/rules/devctl.md": "agy.md",
        }
        for path, template in rules_paths.items():
            current = current_at(path)
            if current is None and repair:
                current = old.get(str(path), {}).get("after")
            current = current or {"body": "", "mode": 0o600}
            if "link" in current:
                raise ValueError("inspect existing rules")
            body = current["body"]
            existing = RULE.search(body)
            count = int(existing is not None)
            if body.count("<!-- devctl:v5 -->") != count or body.count("<!-- /devctl:v5 -->") != count:
                raise ValueError("inspect existing rules")
            newline = "\r\n" if "\r\n" in body else "\n"
            rules = (ROOT / "templates" / template).read_text().replace("\n", newline)
            if existing:
                after = rules if existing.group().endswith("\n") else rules.rstrip("\r\n")
                body = body[:existing.start()] + after + body[existing.end():]
            else:
                body += (newline if body and not body.endswith("\n") else "") + rules
            desired[str(path)] = dict(current, body=body)
        selected = {}
        for name in cfg["extensions"]:
            if name in SKILLS:
                selected.update(skill_sources(name, refresh))
            else:
                from .tools import extension

                exe, target = extension(name, refresh)
                link(BIN / exe, target)
        for skill, rel in BUILTIN_SKILLS.items():
            target = ROOT / rel
            selected[skill] = target
            link(HOME / ".claude/skills" / skill, target)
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
        current = current_at(path)
        prior = old.get(name)
        missing = not current["exists"] if shell_rc.is_rc(path) else current is None
        if prior and not matches(name, current, prior["after"], prior) and not (repair and missing):
            raise ValueError("managed file drift; inspect diff")
        if not prior and current and "link" in (desired[name] or {}):
            if current == desired[name]:
                continue
            raise ValueError("existing unmanaged entry: " + path.name)
        before = prior["before"] if prior else current
        if path == AGY_SETTINGS and prior and not owns_indicators(prior) and not remove:
            before = with_indicators(before, current)
        after = desired[name] if name in desired else merged(
            name, current, before, display=owns_indicators(prior)
        )
        if name in desired:
            new[name] = dict(before=before, after=after)
            if path == AGY_SETTINGS:
                new[name].update(schema_version=2, managed_keys=list(AGY_KEYS))
            if prior and matches(name, current, prior["after"], prior) and matches(
                name, after, prior["after"], new[name]
            ) and (path != AGY_SETTINGS or owns_indicators(prior)):
                new[name] = prior
        if shell_rc.is_rc(path):
            body = images[name][0] if images[name] is not None else None
            if shell_rc.compose(images[name], after, current) != body:
                changes[name] = after
        elif after != current:
            changes[name] = after
    before = checkpoint(set(new) | set(old), images=images, manifest=old)
    transaction(before, images, changes, new, cfg, verify_manifest)
    return recreated
