"""Audit actual blobs and all new commits. Never echo a match, path or identity."""

import json
import re

from .core import ROOT, choices, command, config, read, write

BOT = "Development Settings Bot <development-settings@users.noreply.github.com>"
ALLOWED = set(
    """
.gitignore .gitattributes README.md install.sh install.ps1 devctl devctl.ps1 choices.json defaults.json
.github/workflows/test.yml templates/SKILL.md templates/rules.md templates/agy.md kit/agy.py kit/agy-schema.json tests/test_agy.py
skills/bw-spec-sheet/SKILL.md skills/bw-spec-sheet/assets/template.html
kit/__init__.py kit/core.py kit/providers.py kit/policy.py kit/controller.py
kit/settings.py kit/memory.py kit/intent.py kit/manage.py kit/codex_config.py kit/shell_rc.py kit/tools.py kit/agents.py kit/cli.py kit/privacy.py kit/report.py
kit/workflow_schema.py kit/workflow_io.py kit/workflow_state.py kit/workflow.py
kit/workflow-plan.json kit/workflow-feedback.json kit/workflow-review.json tests/test_workflow.py
tests/test_kit.py tests/test_context.py tests/test_agents.py tests/windows.ps1 tests/ubuntu.sh tests/benchmark.py
dashboard/orca-plugin.json dashboard/tsconfig.json dashboard/src/worker.ts
dashboard/src/panel.tsx dashboard/src/panel.check.ts dashboard/src/protocol.ts
dashboard/src/panel.test.tsx dashboard/src/worker.test.ts
""".split()
)
BLOCK = re.compile(
    r"(?i)(?:/(?:home|users|root|mnt/[a-z]|private/var|tmp)/[^\s/]+|[a-z]:[\\/]users[\\/]|"
    r"[\w.+-]+@[\w.-]+\.[a-z]{2,}|https?://[^/\s]+@|"
    r"(?:gh[pousr]_|github_pat_|sk-|AIza|xox[baprs]-|AKIA)[\w-]{12,}|"
    r"-----BEGIN [A-Z ]*PRIVATE KEY|bearer\s+[\w.=-]{10,}|"
    r"(?:api[_-]?key|access[_-]?token|password|secret)[\"']?\s*[:=]\s*[\"']?[\w+/-]{6,}|"
    r"(?:orca_session_id:|task_|ctx_)[a-f\d-]{10,}|"
    r"\b(?:\d{1,3}\.){3}\d{1,3}\b|\b(?:[\da-f]{2}:){5}[\da-f]{2}\b)"
)


def inspect(name, text, *, allow_legacy=False):
    if name not in ALLOWED or len(text.encode("utf-8")) > 150000 or "\0" in text or BLOCK.search(text.replace(BOT, "")):
        raise ValueError("privacy audit blocked")
    if name == "defaults.json":
        from .settings import unique, validate_defaults

        validate_defaults(json.loads(text, object_pairs_hook=unique), allow_legacy=allow_legacy)
    if name == "choices.json":
        data = choices(json.loads(text))
        if text != json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n":
            raise ValueError("non-canonical choices")


def git(*args):
    return command(["git", "--no-replace-objects", *args], cwd=ROOT)


def tree(ref=None):
    listing = git("ls-tree", "-r", "-z", ref) if ref else git("ls-files", "-s", "-z")
    names = set()
    for line in listing.split("\0"):
        if not line:
            continue
        meta, name = line.split("\t", 1)
        mode, second, third = meta.split()
        if mode not in ("100644", "100755") or not ref and third != "0":
            raise ValueError("unsafe index")
        names.add(name)
        inspect(name, git("cat-file", "blob", third if ref else second), allow_legacy=ref is not None)
    if "defaults.json" not in names and ref is None:
        raise ValueError("missing defaults")


def audit(ref="HEAD"):
    tree()
    refs = git("rev-list", ref).splitlines()
    for ref in refs:
        headers, message = git("cat-file", "commit", ref).split("\n\n", 1)
        for line in headers.splitlines():
            if not (
                re.fullmatch(r"(tree|parent) [a-f0-9]{40,64}", line)
                or re.fullmatch(r"(author|committer) " + re.escape(BOT) + r" \d+ \+0000", line)
            ):
                raise ValueError("unapproved metadata")
        if message.strip() not in (
            "Publish Development Settings v5",
            "Sync portable choices",
            "Route by task and share scoped local knowledge",
        ):
            raise ValueError("unapproved commit message")
        tree(ref)
    return len(refs)


def pre_push(lines):
    for line in lines:
        local, sha, remote, _ = line.split()
        if not (
            local.startswith("refs/heads/")
            and remote.startswith("refs/heads/")
            and re.fullmatch("[a-f0-9]{40,64}", sha)
            and int(sha, 16)
        ):
            raise ValueError("only audited branches may be pushed")
        audit(sha)


def sync(direction):
    file = ROOT / "choices.json"
    if file.is_symlink():
        raise ValueError("refusing linked choices")
    tree()
    if direction == "export":
        cfg = config()
        value = choices({k: cfg[k] for k in ("profile", "extensions")})
        inspect(file.name, json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n")
        write(file, value, 0o644)
    else:
        inspect(file.name, file.read_text())
        from .manage import configure

        configure(dict(config(), **choices(read(file))))
