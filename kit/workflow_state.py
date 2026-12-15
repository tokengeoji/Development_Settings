"""Owner-only snapshots and reproducible Git change boundaries."""

import difflib
import hashlib
import os
import re
import stat
from pathlib import Path

from . import workflow_schema as schema
from .core import ROOT, STATE, branch_key, fingerprint, now, workspace, write
from .workflow_io import git, read_file, text_fragment

STATES = frozenset((
    "completed", "planned", "running", "paused", "blocked", "stalled", "consensus_failed",
    "needs_followup", "awaiting_evidence", "invalid_output", "withheld", "uncertain", "failed",
))
TERMINAL = STATES - {"running", "paused", "awaiting_evidence", "uncertain", "planned"}
FOLDER = STATE / "workflows"
MAX_BYTES = 2 * 1024 * 1024
FILE_LIMIT = 2 * 1024 * 1024


def scope():
    if any(os.getenv(name) for name in ("GIT_DIR", "GIT_COMMON_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE",
                                         "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES")):
        raise ValueError("workflow Git environment overrides are unsupported")
    project, root = workspace()
    top = git(root, "rev-parse", "--show-toplevel").decode().strip()
    if top != root or Path(root).resolve() != Path(root) or (Path(root) / ".git").is_symlink():
        raise ValueError("workflow requires the real Git workspace")
    return dict(project=project, branch=branch_key(), root=fingerprint(root)), root


def location(key):
    if not schema.RUN.fullmatch(key):
        raise ValueError("invalid workflow ID")
    if FOLDER.resolve() != FOLDER.absolute() or FOLDER.resolve().is_relative_to(ROOT) or any(
        (p / ".git").exists() or (p / ".git").is_symlink() for p in (FOLDER, *FOLDER.parents)
    ):
        raise ValueError("unsafe workflow state directory")
    for directory in (STATE, FOLDER):
        if directory.exists():
            st = directory.lstat()
            if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
                raise ValueError("unsafe workflow state directory")
    return FOLDER / (key + ".json")


def load(key, current_scope, *, optional=False):
    file = location(key)
    try:
        fd = os.open(file, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        if optional:
            return None
        raise ValueError("unknown workflow") from None
    try:
        with os.fdopen(fd, "rb") as stream:
            st = os.fstat(stream.fileno())
            if (not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_nlink != 1
                    or st.st_mode & 0o077 or st.st_size > MAX_BYTES):
                raise ValueError("unsafe workflow snapshot")
            raw = stream.read(MAX_BYTES + 1)
        data = schema.decode(raw)
        checksum = data.pop("checksum")
        if (len(raw) > MAX_BYTES or data.get("schema_version") != 1 or data.get("id") != key
                or type(data.get("revision")) is not int or data.get("state") not in STATES
                or not 1 <= data.get("stage", 0) <= 5 or checksum != schema.digest(data)):
            raise ValueError("invalid workflow snapshot")
    except (ValueError, AttributeError, KeyError, TypeError):
        raise ValueError("invalid workflow snapshot") from None
    if data.get("scope") != current_scope:
        if optional:
            return None
        raise ValueError("workflow belongs to another workspace or branch")
    return data


def save(data):
    file = location(data["id"])
    if file.exists():
        previous = load(data["id"], data["scope"])
        if previous["revision"] != data["revision"]:
            raise ValueError("workflow revision changed")
    data.update(revision=data["revision"] + 1, updated=now())
    blob = schema.canonical(dict(data, checksum=schema.digest(data))) + b"\n"
    if len(blob) > MAX_BYTES:
        raise ValueError("workflow snapshot exceeds budget")
    write(file, blob)


def recent(current_scope):
    location("0" * 16)
    records = []
    for file in FOLDER.glob("*.json"):
        if schema.RUN.fullmatch(file.stem):
            data = load(file.stem, current_scope, optional=True)
            if data:
                records.append(data)
    return sorted(records, key=lambda item: (-item["updated"], item["id"]))


def head(root):
    value = git(root, "rev-parse", "--verify", "-q", "HEAD", optional=True)
    if value is None:
        return None
    oid = value.decode().strip()
    if not re.fullmatch(r"[a-f0-9]{40,64}", oid):
        raise ValueError("invalid workflow Git HEAD")
    return oid


def sha(data):
    return hashlib.sha256(data).hexdigest()


def blob(root, oid, name):
    address = oid + ":" + schema.path(name)
    size = int(git(root, "cat-file", "-s", address, limit=32))
    if size > FILE_LIMIT:
        raise ValueError("workflow object exceeds budget")
    return git(root, "cat-file", "blob", address, limit=FILE_LIMIT)


def changes(root):
    entries = git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all").split(b"\0")
    result = {}
    index = 0
    while index < len(entries) - 1:
        item = entries[index]
        index += 1
        code, name = item[:2], item[3:]
        result[name] = code
        if b"R" in code or b"C" in code:
            result[entries[index]] = code
            index += 1
    return result


def validate_path(root, name):
    location = Path(root) / schema.path(name)
    for parent in location.parents:
        if parent == Path(root):
            break
        if parent.is_symlink() or parent.exists() and not parent.is_dir():
            raise ValueError("approved target has an unsafe parent")
    if location.is_symlink() or location.exists() and not location.is_file():
        raise ValueError("approved target is not a regular file")


def current_file(root, name):
    try:
        data, mode = read_file(root, name, FILE_LIMIT)
        return dict(sha256=sha(data), mode=mode), data
    except FileNotFoundError:
        return dict(sha256=None, mode=None), b""


def other_changes(root, dirty, targets):
    items = []
    for raw, status in sorted(dirty.items()):
        if raw in targets:
            continue
        name = os.fsdecode(raw)
        # Store only hashes of Git status and file metadata for out-of-scope changes.
        try:
            st = (Path(root) / name).lstat()
            info = [st.st_mode, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns]
        except FileNotFoundError:
            info = None
        items.append([sha(raw), status.hex(), info])
    staged = git(root, "diff", "--cached", "--raw", "-z", "--no-ext-diff", "--no-textconv")
    return schema.digest([items, sha(staged)])


def baseline(root, plan):
    dirty, oid = changes(root), head(root)
    targets = {}
    for change in plan["changes"]:
        name, operation = change["path"], change["operation"]
        current, _ = current_file(root, name)
        if name.encode() in dirty or (operation == "create") != (current["mode"] is None):
            raise ValueError("approved target conflicts with existing workspace changes")
        if operation != "create":
            if oid is None or sha(blob(root, oid, name)) != current["sha256"]:
                raise ValueError("approved target has no clean starting blob")
            stage = git(root, "ls-files", "--stage", "--", name).split()
            if not stage or int(stage[0], 8) != current["mode"]:
                raise ValueError("approved target mode changed")
        targets[name] = dict(current, status="absent" if current["mode"] is None else "clean")
    expected = {name: {k: record[k] for k in ("sha256", "mode")} for name, record in targets.items()}
    return dict(baseline_head=oid, baseline_files=targets, expected=expected,
                outside=other_changes(root, dirty, {name.encode() for name in targets}))


def verify(root, data, allowed=()):
    if scope()[0] != data["scope"] or head(root) != data["baseline_head"]:
        raise ValueError("workflow Git HEAD changed")
    outside = other_changes(root, changes(root), {name.encode() for name in data["expected"]})
    if outside != data["outside"]:
        raise ValueError("workspace changed outside approved paths")
    current = {name: current_file(root, name)[0] for name in data["expected"]}
    changed = [name for name, status in current.items() if data["expected"][name] != status]
    if not set(changed) <= set(allowed):
        raise ValueError("workspace changed outside the active task")
    return current, changed


def review_diff(root, data):
    verify(root, data)
    report = []
    for name, original in data["baseline_files"].items():
        current, after = current_file(root, name)
        if current == {key: original[key] for key in ("mode", "sha256")}:
            continue
        before = b"" if original["status"] == "absent" else blob(root, data["baseline_head"], name)
        if original["status"] != "absent" and sha(before) != original["sha256"]:
            raise ValueError("workflow baseline blob changed")
        try:
            first, last = text_fragment(before).splitlines(), text_fragment(after).splitlines()
            patch = "\n".join(difflib.unified_diff(first, last, n=2))
            item = dict(path=name, diff=patch, mode_before=original["mode"], mode_after=current["mode"])
            if len(schema.canonical([*report, item])) > 18000:
                raise ValueError("review diff budget")
        except (ValueError, UnicodeError):
            item = dict(path=name, omitted="source unavailable within the review boundary")
        report.append(item)
    return report
