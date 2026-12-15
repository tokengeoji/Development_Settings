"""Extensible AI coding agent registry, detection, and idempotent installation."""

from dataclasses import dataclass
import os
import platform
import shutil
import subprocess
from pathlib import Path
from typing import Callable

from . import tools
from .core import BIN, HOME, run


@dataclass(frozen=True)
class AgentSpec:
    id: str
    name: str
    binary: str
    aliases: tuple[str, ...]
    requires: tuple[str, ...]
    method: str
    login_hint: str
    docs_url: str
    installer: Callable[[str, str], Path]
    platform_notes: dict[str, str]


def _install_codex(node_arch, deb):
    return tools.npm("@openai/codex", "codex")


def _install_agy(node_arch, deb):
    return tools.agy(deb)


def _install_claude(node_arch, deb):
    return tools.claude(node_arch)


REGISTRY: dict[str, AgentSpec] = {
    "codex": AgentSpec(
        id="codex",
        name="OpenAI Codex CLI",
        binary="codex",
        aliases=("openai-codex",),
        requires=("node", "npm"),
        method="private npm package (@openai/codex@latest) with engine and version verification",
        login_hint="codex login",
        docs_url="https://developers.openai.com/codex/cli/",
        installer=_install_codex,
        platform_notes={
            "Linux": "Installed into devctl private store via npm (@openai/codex@latest).",
            "Darwin": "Install via npm install -g @openai/codex or brew install codex.",
            "Windows": "Use WSL2 Ubuntu with devctl or npm install -g @openai/codex.",
        },
    ),
    "agy": AgentSpec(
        id="agy",
        name="Google Antigravity CLI",
        binary="agy",
        aliases=("antigravity",),
        requires=("curl",),
        method="official antigravity.google manifest with SHA-512 verification",
        login_hint="agy login",
        docs_url="https://antigravity.google/docs/getting-started/?tab=cli",
        installer=_install_agy,
        platform_notes={
            "Linux": "Installed into devctl private store from official antigravity.google SHA-512 manifest.",
            "Darwin": "Install via curl -fsSL https://antigravity.google/cli/install.sh | bash.",
            "Windows": "Use WSL2 Ubuntu with devctl or follow official Antigravity CLI docs.",
        },
    ),
    "claude": AgentSpec(
        id="claude",
        name="Anthropic Claude Code CLI",
        binary="claude",
        aliases=("claude-code", "claudecode"),
        requires=("curl",),
        method="official downloads.claude.ai release manifest with SHA-256 verification",
        login_hint="claude (sign in on first launch)",
        docs_url="https://code.claude.com/docs/en/overview",
        installer=_install_claude,
        platform_notes={
            "Linux": "Installed into devctl private store from official downloads.claude.ai SHA-256 manifest.",
            "Darwin": "Install via curl -fsSL https://claude.ai/install.sh | bash.",
            "Windows": "Use WSL2 Ubuntu with devctl or irm https://claude.ai/install.ps1 | iex.",
        },
    ),
}

DEFAULT_AGENTS: tuple[str, ...] = ("codex", "agy", "claude")

_ALIASES: dict[str, str] = {
    alias: spec.id
    for spec in REGISTRY.values()
    for alias in (spec.id, spec.binary, *spec.aliases)
}


def resolve_selection(selected=None, *, skip=False):
    if skip:
        return []
    if selected is None:
        return list(DEFAULT_AGENTS)
    raw_items = [selected] if isinstance(selected, str) else list(selected)
    tokens = []
    for item in raw_items:
        for part in str(item).split(","):
            name = part.strip().lower()
            if name:
                tokens.append(name)
    if not tokens:
        return []
    resolved = []
    for token in tokens:
        if token == "all":
            for agent_id in DEFAULT_AGENTS:
                if agent_id not in resolved:
                    resolved.append(agent_id)
            continue
        if token == "none":
            return []
        canonical = _ALIASES.get(token)
        if not canonical:
            valid = ", ".join(REGISTRY)
            raise ValueError(f"unknown agent '{token}'; supported: {valid}")
        if canonical not in resolved:
            resolved.append(canonical)
    return resolved


def path_status(caller_path=None):
    path = os.environ.get("PATH", os.defpath) if caller_path is None else caller_path
    entries = [p for p in path.split(os.pathsep) if p]
    resolved_entries = set()
    for entry in entries:
        try:
            resolved_entries.add(str(Path(entry).expanduser().resolve(strict=False)))
        except (OSError, RuntimeError):
            resolved_entries.add(entry)
    devctl_bin = str(BIN.resolve(strict=False))
    local_bin = str((HOME / ".local/bin").resolve(strict=False))
    return dict(
        devctl_bin_in_path=devctl_bin in resolved_entries or str(BIN) in entries,
        local_bin_in_path=local_bin in resolved_entries or str(HOME / ".local/bin") in entries,
        recommended_export_policy="Explicitly prefer managed binaries in a fresh shell",
        recommended_export='export PATH="$HOME/.local/share/devctl/bin:$HOME/.local/bin:$PATH"',
    )


def usage_dependencies(caller_path=None):
    linux = platform.system() == "Linux"
    wsl = linux and ("microsoft" in platform.release().lower() or bool(os.getenv("WSL_DISTRO_NAME")))
    keyring = shutil.which("secret-tool", path=caller_path)
    gdbus = shutil.which("gdbus", path=caller_path)
    guidance = []
    if linux and not wsl and not keyring:
        guidance.append("Ubuntu: sudo apt-get install -y libsecret-tools. Check apt indexes and universe if unavailable.")
    if linux and not wsl and not gdbus:
        guidance.append("Ubuntu: gdbus is supplied by libglib2.0-bin.")
    if linux and not wsl:
        guidance.append("Refresh Antigravity in Orca Usage after dependencies are available.")
    return dict(
        platform="wsl" if wsl else platform.system().lower(),
        keyring_tool=bool(keyring),
        gdbus=bool(gdbus),
        guidance=guidance,
        runtime="unverified",
    )


def _probe_version(exe):
    try:
        proc = run([str(exe), "--version"], timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    output = (proc.stdout or proc.stderr or "").strip()
    if proc.returncode != 0 or not output:
        return None
    return output.splitlines()[0].strip()[:120]


def _find_binary(binary, cfg=None, caller_path=None):
    found = shutil.which(binary, path=caller_path)
    if found:
        return Path(found), True
    candidates = [
        BIN / binary,
        HOME / ".local/bin" / binary,
        HOME / ".npm-global/bin" / binary,
    ]
    if cfg and isinstance(cfg.get("tools"), dict) and binary in cfg["tools"]:
        candidates.insert(0, Path(cfg["tools"][binary]))
    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate, False
    return None, False


def detect(agent_id, cfg=None, caller_path=None):
    spec = REGISTRY[agent_id]
    path, on_path = _find_binary(spec.binary, cfg=cfg, caller_path=caller_path)
    internal, _ = _find_binary(spec.binary, cfg=cfg)
    active = path if on_path else None
    link = BIN / spec.binary
    configured = (cfg or {}).get("tools", {}).get(spec.binary)
    candidates = [link] + ([Path(configured)] if configured else [])
    managed_path = next((entry for entry in candidates if entry.is_file()
                         and os.access(entry, os.X_OK)), None)
    try:
        shadowed = bool(active and managed_path and not active.samefile(managed_path))
    except OSError:
        shadowed = False
    link_issue = None
    if link.is_symlink() and not link.exists():
        link_issue = "broken_or_inaccessible"
    elif link.exists() and not (link.is_file() and os.access(link, os.X_OK)):
        link_issue = "not_executable"
    managed = False
    if path is not None:
        try:
            resolved = path.resolve(strict=False)
            managed = (
                path == BIN / spec.binary
                or resolved.is_relative_to(tools.STORE.resolve(strict=False))
            )
        except (OSError, RuntimeError):
            managed = False
    version = _probe_version(path) if path is not None else None
    missing_req = [req for req in spec.requires if not shutil.which(req)]
    return dict(
        id=spec.id,
        name=spec.name,
        binary=spec.binary,
        installed=path is not None,
        path=str(path) if path is not None else None,
        version=version,
        active_path=str(active) if active else None,
        managed_path=str(managed_path) if managed_path else None,
        internal_path=str(internal) if internal else None,
        shadowed=shadowed,
        managed_link_issue=link_issue,
        managed=managed,
        on_path=on_path,
        requires=list(spec.requires),
        missing_requires=missing_req,
        install_method=spec.method,
        login_hint=spec.login_hint,
        docs_url=spec.docs_url,
    )


def status_all(selected=None, cfg=None, caller_path=None):
    names = list(REGISTRY) if selected is None else resolve_selection(selected)
    return {agent_id: detect(agent_id, cfg=cfg, caller_path=caller_path) for agent_id in names}


def plan_install(selected, *, upgrade=False, cfg=None, caller_path=None):
    names = resolve_selection(selected)
    system = platform.system()
    machine = platform.machine()
    supported_linux = system == "Linux" and machine in tools.ARCH
    items = {}
    for agent_id in names:
        spec = REGISTRY[agent_id]
        info = detect(agent_id, cfg=cfg, caller_path=caller_path)
        installed = info["internal_path"] is not None
        if installed and not upgrade:
            action = "skip"
            reason = "already installed"
        elif installed and upgrade:
            action = "upgrade"
            reason = "upgrade requested"
        else:
            action = "install"
            reason = "not installed"
        items[agent_id] = dict(
            **info,
            action=action,
            reason=reason,
            platform_note=spec.platform_notes.get(system, spec.platform_notes["Linux"]),
        )
    return dict(
        platform=system,
        arch=machine,
        supported_native_install=supported_linux,
        usage_dependencies=usage_dependencies(caller_path),
        selected=names,
        upgrade=upgrade,
        path=path_status(caller_path),
        agents=items,
    )


def install_agents(
    selected, *, upgrade=False, dry_run=False, cfg=None, ensure_node=None, caller_path=None
):
    names = resolve_selection(selected)
    if dry_run:
        plan = plan_install(names, upgrade=upgrade, cfg=cfg, caller_path=caller_path)
        return dict(dry_run=True, **plan)
    plan = plan_install(names, upgrade=upgrade, cfg=cfg)
    system = platform.system()
    machine = platform.machine()
    results = {}
    binaries = {}
    node_ready = False
    for agent_id in names:
        spec = REGISTRY[agent_id]
        item = plan["agents"][agent_id]
        if item["action"] == "skip":
            results[agent_id] = dict(
                status="skipped",
                reason="already installed",
                path=item["path"],
                version=item["version"],
                managed=item["managed"],
                login_hint=spec.login_hint,
            )
            if cfg and spec.binary in cfg.get("tools", {}):
                binaries[spec.binary] = Path(cfg["tools"][spec.binary])
            continue
        if system != "Linux" or machine not in tools.ARCH:
            note = spec.platform_notes.get(system, "Install on Linux x86_64/arm64 or WSL2.")
            raise ValueError(f"unsupported platform for {spec.id} ({system}/{machine}): {note}")
        node_arch, deb, _ = tools.ARCH[machine]
        if "curl" in spec.requires and not shutil.which("curl"):
            raise ValueError(f"missing prerequisite 'curl' for {spec.id}")
        if "npm" in spec.requires and not shutil.which("npm"):
            if ensure_node is not None and not node_ready:
                ensure_node()
                node_ready = True
            elif not node_ready:
                node_tools = tools.node_lts(node_arch)
                binaries.update(node_tools)
                node_ready = True
            if not shutil.which("npm"):
                raise ValueError(f"missing prerequisite 'npm' for {spec.id}")
        exe = spec.installer(node_arch, deb)
        binaries[spec.binary] = exe
        results[agent_id] = dict(
            status="upgraded" if item["installed"] else "installed",
            path=str(BIN / spec.binary),
            target=str(exe),
            version=_probe_version(exe),
            managed=True,
            login_hint=spec.login_hint,
        )
    return dict(
        dry_run=False,
        selected=names,
        upgrade=upgrade,
        path=path_status(caller_path),
        usage_dependencies=usage_dependencies(caller_path),
        agents=results,
        binaries=binaries,
    )
