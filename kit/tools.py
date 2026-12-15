"""Versioned private tool store. Publish links only after all probes succeed."""

import hashlib
import json
import os
import platform
import re
import tarfile
import tempfile
from pathlib import Path

from .core import PACKAGES, STATE, command, read, write

STORE = STATE / "tools"
ARCH = {"x86_64": ("x64", "amd64", "x86_64"), "aarch64": ("arm64", "arm64", "aarch64")}
CURL = ["curl", "--proto", "=https", "--proto-redir", "=https", "-fsSL", "--retry", "3"]


def fetch(url):
    return command([*CURL, url], timeout=120)


def github(repo, pattern):
    release = json.loads(fetch("https://api.github.com/repos/" + repo + "/releases/latest"))
    if release["prerelease"] or release["draft"]:
        raise ValueError("unstable release")
    for asset in release["assets"]:
        if re.fullmatch(pattern, asset["name"]):
            return asset["browser_download_url"], asset["digest"], release["tag_name"]
    raise ValueError("no compatible release for " + repo)


def extract_node(src, data):
    # Jammy's tarfile backport checks relative links from the archive root.
    # Recreate only Node's two known launchers after filtered extraction.
    def members():
        for item in src:
            if item.issym():
                path = Path(item.name)
                if (
                    len(path.parts) != 3
                    or path.parent.name != "bin"
                    or path.name not in ("npm", "npx")
                    or item.linkname != f"../lib/node_modules/npm/bin/{path.name}-cli.js"
                ):
                    raise ValueError("unexpected Node link")
                continue
            if not (item.isdir() or item.isfile()):
                raise ValueError("unexpected Node archive entry")
            yield item

    src.extractall(data, members=members(), filter="data")
    (folder,) = data.glob("*/bin")
    for name in ("npm", "npx"):
        target = f"../lib/node_modules/npm/bin/{name}-cli.js"
        if not (folder / target).is_file():
            raise ValueError("missing Node launcher")
        (folder / name).symlink_to(target)


def unpack(tool, url, digest, *, raw=False):
    algorithm, expected = digest.split(":")
    if algorithm not in ("sha256", "sha512") or not re.fullmatch("[0-9a-f]{64,128}", expected):
        raise ValueError("missing release digest")
    root = STORE / tool / expected
    if not root.exists():
        root.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root.parent) as work:
            archive = Path(work) / "asset"
            command([*CURL, "-o", str(archive), url], timeout=1800)
            h = hashlib.new(algorithm)
            with archive.open("rb") as src:
                for chunk in iter(lambda: src.read(1048576), b""):
                    h.update(chunk)
            if h.hexdigest() != expected:
                raise ValueError("release checksum mismatch")
            data = Path(work) / "store"
            data.mkdir()
            if raw:
                archive.chmod(0o755)
                archive.rename(data / tool)
            else:
                with tarfile.open(archive) as src:
                    if tool == "node":
                        extract_node(src, data)
                    else:
                        src.extractall(data, filter="data")
            data.rename(root)
    return root


def packaged(repo, pattern, name, glob):
    url, digest, version = github(repo, pattern)
    file = next(unpack(name, url, digest).glob(glob))
    verify(file, version)
    return file


def verify(exe, version=None, flag="--version"):
    result = command([str(exe), flag], cwd=STATE, timeout=60)
    if version and version.lstrip("v") not in result:
        raise ValueError("unexpected version for " + exe.name)
    return result


def npm(pkg, exe):
    version = command(["npm", "view", pkg + "@latest", "version"], cwd=STATE, timeout=90).strip()
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError("no stable release")
    root = STORE / exe / version
    if not root.exists():
        root.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root.parent) as stage:
            command(
                [
                    "npm",
                    "install",
                    "--prefix",
                    stage,
                    "--engine-strict",
                    "--ignore-scripts",
                    "--no-audit",
                    "--no-fund",
                    "--save-exact",
                    pkg + "@" + version,
                ],
                cwd=STATE,
                timeout=600,
            )
            Path(stage).rename(root)
    binary = root / "node_modules/.bin" / exe
    verify(binary, version if exe == "codex" else None, "--version" if exe == "codex" else "--help")
    return binary


def extension(name, refresh):
    pointer = STORE / (name + ".json")
    old = read(pointer)
    if old and Path(old[1]).is_file() and not refresh:
        verify(Path(old[1]), flag="--help")
        return old
    if name == "rtk":
        exe = "rtk"
        arch = ARCH[platform.machine()][2]
        target = packaged("rtk-ai/rtk", f"rtk-{arch}-unknown-linux-musl.tar.gz", exe, "**/rtk")
    else:
        pkg, exe = PACKAGES[name]
        target = npm(pkg, exe)
    write(pointer, [exe, str(target)])
    return exe, target


def node_lts(arch):
    base = "https://nodejs.org/dist/"
    version = next(
        v["version"]
        for v in json.loads(fetch(base + "index.json"))
        if v["lts"] and "linux-" + arch in v["files"]
    )
    url = base + version + "/"
    filename = "node-" + version + "-linux-" + arch + ".tar.xz"
    sha = next(
        row.split()[0]
        for row in fetch(url + "SHASUMS256.txt").splitlines()
        if row.split()[-1] == filename
    )
    folder = next(unpack("node", url + filename, "sha256:" + sha).glob("*/bin"))
    verify(folder / "node", version)
    os.environ["PATH"] = str(folder) + os.pathsep + os.environ["PATH"]
    return {tool: folder / tool for tool in ("node", "npm", "npx")}


def agy(arch):
    script = fetch("https://antigravity.google/cli/install.sh")
    base = re.search(r'^DOWNLOAD_BASE_URL="(https://[a-z0-9.-]+)"', script, re.M)[1]
    manifest = json.loads(fetch(base + "/manifests/linux_" + arch + ".json"))
    url = manifest["url"]
    raw = ".tar.gz" not in url
    root = unpack("agy", url, "sha512:" + manifest["sha512"], raw=raw)
    exe = root / ("agy" if raw else "antigravity")
    verify(exe, manifest["version"])
    return exe


def claude(arch):
    base = "https://downloads.claude.ai/claude-code-releases"
    version = fetch(base + "/latest").strip()
    if not re.fullmatch(r"\d+\.\d+\.\d+(?:-[A-Za-z0-9._-]+)?", version):
        raise ValueError("invalid claude version")
    manifest = json.loads(fetch(f"{base}/{version}/manifest.json"))
    musl = (
        Path("/lib/libc.musl-x86_64.so.1").exists()
        or Path("/lib/libc.musl-aarch64.so.1").exists()
    )
    key = f"linux-{arch}-musl" if musl else f"linux-{arch}"
    entry = manifest.get("platforms", {}).get(key)
    if not entry or not re.fullmatch(r"[a-f0-9]{64}", entry.get("checksum", "")):
        raise ValueError("no compatible claude release for " + key)
    url = f"{base}/{version}/{key}/claude"
    root = unpack("claude", url, "sha256:" + entry["checksum"], raw=True)
    exe = root / "claude"
    verify(exe, version)
    return exe


def install_tools(desktop, selected_agents=None, upgrade=False, cfg=None):
    from . import agents as agent_store

    node_arch, deb, rust = ARCH[platform.machine()]
    tools = node_lts(node_arch)
    tools["gh"] = packaged("cli/cli", f"gh_.*_linux_{deb}.tar.gz", "gh", "*/bin/gh")
    uv = packaged("astral-sh/uv", f"uv-{rust}-unknown-linux-gnu.tar.gz", "uv", "*/uv")
    tools["uv"] = uv
    command([str(uv), "python", "install", "3.13", "--upgrade", "--no-bin"], cwd=STATE, timeout=600)
    python = command([str(uv), "python", "find", "--managed-python", "3.13"], cwd=STATE).strip()
    verify(Path(python), "3.13.")
    tools["devctl-python"] = python
    chosen = (
        list(agent_store.DEFAULT_AGENTS)
        if selected_agents is None
        else agent_store.resolve_selection(selected_agents)
    )
    if chosen:
        installed_agents = agent_store.install_agents(
            chosen, upgrade=upgrade, cfg=cfg, ensure_node=lambda: tools
        )
        for binary, exe in installed_agents["binaries"].items():
            tools[binary] = exe
    tools["orca"] = packaged(
        "stablyai/orca", f"orca-server-linux-{node_arch}.tar.gz", "orca", "*/bin/orca-ide"
    )
    if desktop:
        suffix = "-arm64" if node_arch == "arm64" else ""
        url, digest, version = github("stablyai/orca", "orca-linux" + suffix + ".AppImage")
        tools["orca-desktop"] = unpack("orca-desktop", url, digest, raw=True) / "orca-desktop"
    # Run the official skill planner with the same executables the user will see.
    with tempfile.TemporaryDirectory(dir=STORE) as path:
        for name, exe in tools.items():
            (Path(path) / name).symlink_to(exe)
        env = {**os.environ, "PATH": path + os.pathsep + os.environ["PATH"]}
        command(
            [str(tools["orca"]), "skills", "install", "--all", "--json"], cwd=STATE, timeout=120, env=env
        )
    return tools
