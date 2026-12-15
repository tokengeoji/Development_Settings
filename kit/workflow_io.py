"""Build redacted context and transport one bounded, isolated schema turn."""

import json
import os
import re
import selectors
import shutil
import signal
import stat
import subprocess
import tempfile
import time
from pathlib import Path

from . import workflow_schema as schema
from .core import ROOT, STATE
from .providers import child_env

WIRE = 96 * 1024
TIMEOUT = 600
STDOUT = 2 * 1024 * 1024
STDERR = 128 * 1024
LINE = 256 * 1024
LIMIT = re.compile(rb"rate.limit|quota.exceeded|insufficient.quota|resource.exhausted", re.I)
def agy_read_settings(*, structured=False):
    actions = ["command", "write_file", "execute_url", "read_url", "mcp"]
    if structured:
        actions.append("read_file")
    return dict(
        toolPermission="request-review",
        allowNonWorkspaceAccess=False,
        enableTerminalSandbox=True,
        permissions={"deny": [f"{action}(*)" for action in actions]},
    )


AGY_SETTINGS = agy_read_settings(structured=True)


class TurnFailure(Exception):
    def __init__(self, state, reason, reset=None):
        self.state, self.reason, self.reset = state, reason, reset
        super().__init__(reason)


def git(root, *args, limit=2 * 1024 * 1024, optional=False):
    with tempfile.TemporaryFile() as output:
        result = subprocess.run(
            ["git", "--no-optional-locks", "--no-replace-objects", *args],
            cwd=root, env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
            stdout=output, stderr=subprocess.DEVNULL, timeout=15,
        )
        if optional and result.returncode == 1:
            return None
        if result.returncode or output.tell() > limit:
            raise ValueError("workflow Git input unavailable")
        output.seek(0)
        return output.read(limit)


def files_in_index(root):
    files = set()
    excluded = 0
    for entry in git(root, "ls-files", "--stage", "-z").split(b"\0"):
        if not entry:
            continue
        try:
            meta, name = entry.decode("utf-8").split("\t", 1)
            mode, _, stage = meta.split()
            schema.require(mode in ("100644", "100755") and stage == "0")
            files.add(schema.path(name))
        except (ValueError, UnicodeError):
            excluded += 1
    return files, excluded


def read_file(root, name, limit, *, prefix=False):
    parts = schema.path(name).split("/")
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in parts[:-1]:
            parent = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = parent
        with os.fdopen(os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd), "rb") as stream:
            before = os.fstat(stream.fileno())
            schema.require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1)
            schema.require(prefix or before.st_size <= limit)
            data = stream.read(limit + 1)
            after = os.fstat(stream.fileno())
            named = os.stat(parts[-1], dir_fd=fd, follow_symlinks=False)
            compare = lambda s: (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns, s.st_mode)
            schema.require(compare(before) == compare(after) == compare(named))
            return data, 0o100755 if before.st_mode & stat.S_IXUSR else 0o100644
    finally:
        os.close(fd)


def text_fragment(data):
    value = data.decode("utf-8")
    if not schema.safe(value) or "\0" in value:
        raise schema.Withheld("workflow source withheld")
    return value


def build_context(root, goal, files=(), scope=None, *, hints=()):
    tracked, redacted = files_in_index(root)
    candidates = tracked if scope is None else tracked & set(scope)
    if not set(files) <= candidates:
        raise schema.Withheld("requested context unavailable")
    mentioned = [*hints, *re.findall(r"[\w./-]+", goal)]
    priority = list(dict.fromkeys([*files, *(name for name in mentioned if name in candidates)]))
    words = set(re.findall(r"[\w]{2,}", goal.lower()))
    others = sorted(candidates - set(priority), key=lambda p: (-len(words & set(re.findall(r"\w+", p.lower()))), p))
    manifest = dict(included=[], truncated=[], omitted_count=0, redacted_count=redacted)
    context = dict(context_manifest=manifest, files={})
    entries = {}
    for name in (priority + others)[:200]:
        try:
            data, _ = read_file(root, name, 6144, prefix=True)
            shortened = len(data) > 6144
            if shortened:
                if b"\0" in data:
                    raise schema.Withheld("workflow source withheld")
                data = data[:6144].rpartition(b"\n")[0]
                if not data:
                    raise schema.Withheld("workflow source has no bounded line")
            text = text_fragment(data)
            score = len(words & set(re.findall(r"\w+", name.lower() + "\n" + text.lower())))
            entries[name] = (text, shortened, score)
        except (OSError, ValueError):
            if name in files:
                raise schema.Withheld("requested context unavailable") from None
            manifest["redacted_count"] += 1
    ordered = priority + sorted(entries.keys() - set(priority), key=lambda p: (-entries[p][2], p))
    for name in ordered:
        if name not in entries:
            continue
        content, shortened, _ = entries[name]
        manifest["included"].append(name)
        if shortened:
            manifest["truncated"].append(name)
        context["files"][name] = content
        if len(schema.canonical(context)) > 32700:
            manifest["included"].pop()
            if shortened:
                manifest["truncated"].pop()
            del context["files"][name]
            if name in files:
                raise schema.Withheld("requested context exceeds budget")
    manifest["omitted_count"] = len(candidates) - len(manifest["included"])
    return context


def args_for(role, spec, cwd):
    basename = "codex" if spec["agent"] == "codex" else "agy"
    binary = shutil.which(basename)
    if not binary:
        raise TurnFailure("blocked", "official provider executable unavailable")
    which = {"planner": "plan", "plan_reviewer": "feedback", "deliverable_reviewer": "review"}[role]
    contract = ROOT / "kit" / ("workflow-" + which + ".json")
    expected = {"plan": schema.PLAN, "feedback": schema.FEEDBACK, "review": schema.REVIEW}[which]
    if contract.is_symlink() or schema.decode(contract.read_bytes()) != expected:
        raise TurnFailure("blocked", "workflow schema unavailable")
    model, effort = spec["model"], spec["effort"]
    if basename == "codex":
        return [
            str(Path(binary).resolve()), "exec", "--ephemeral", "--json", "-m", model,
            "-C", cwd, "--skip-git-repo-check", "--sandbox", "read-only",
            "-c", 'sandbox_mode="read-only"', "-c", "model_reasoning_effort=" + json.dumps(effort),
            "-c", 'web_search="disabled"', "-c", "mcp_servers={}", "-c", 'approval_policy="never"',
            "-c", 'history.persistence="none"', "--disable", "shell_tool", "--disable", "apps",
            "--disable", "multi_agent", "--disable", "multi_agent_v2",
            "--disable", "skill_mcp_dependency_install", "--output-schema", str(contract), "-",
        ]
    return [
        str(Path(binary).resolve()), "--sandbox", "--mode", "plan", "--disable-slash-commands",
        "--settings", json.dumps(AGY_SETTINGS), "--print-timeout", "600s", "--log-file", os.devnull,
        "--input-format", "stream-json", "--output-format", "stream-json",
        "--model", model, "--effort", effort, "--json-schema", str(contract),
    ]


AGY_ACTION_FIELDS = {
    "toolinfo", "toolcall", "tooluse", "toolrequest", "permissionrequest", "subagentinfo",
}
AGY_ACTION_TYPE = re.compile(
    r"(?:^|_)(?:tool(?:_call|_use|_request|_execution)?|permission(?:_request)?|sub_?agent|"
    r"function_call|command_execution|run_command|write_file|edit_file|read_file)(?:_|$)"
)


def validate_agy_event(value):
    if isinstance(value, list):
        for entry in value:
            validate_agy_event(entry)
    elif isinstance(value, dict):
        for field, entry in value.items():
            key = re.sub(r"[^a-z]", "", field.lower())
            schema.require(key not in AGY_ACTION_FIELDS)
            if key in ("type", "steptype") and isinstance(entry, str):
                kind = re.sub(r"(?<=[a-z])(?=[A-Z])", "_", entry)
                schema.require(not AGY_ACTION_TYPE.search(kind.lower().replace("-", "_")))
            validate_agy_event(entry)


def parse_events(output, agent):
    lines = output.split(b"\n")
    schema.require(lines.pop() == b"" and 0 < len(lines) <= 2048)
    events = []
    for line in lines:
        schema.require(len(line) <= LINE)
        event = schema.decode(line)
        schema.require(type(event) is dict)
        events.append(event)
    candidates = []
    if agent == "codex":
        if events[-1].get("type") == "turn.failed" and LIMIT.search(schema.canonical(events[-1].get("error"))):
            raise TurnFailure("paused", "provider reported a limit")
        schema.require(events[-1].get("type") == "turn.completed")
        for event in events:
            kind = event.get("type")
            if kind in ("thread.started", "turn.started"):
                continue
            if kind == "turn.completed":
                schema.require(event is events[-1])
                continue
            schema.require(kind in ("item.started", "item.updated", "item.completed"))
            item = event.get("item")
            schema.require(type(item) is dict and item.get("type") in ("reasoning", "agent_message"))
            if kind == "item.completed" and item["type"] == "agent_message":
                schema.require(type(item.get("text")) is str)
                candidates.append(schema.decode(item["text"]))
    else:
        schema.require(events[-1].get("event") == "result")
        for event in events[:-1]:
            kind = event.get("event")
            schema.require(kind in ("init", "delta", "step_update"))
            if kind == "init":
                event = {key: value for key, value in event.items() if key != "tools"}
            validate_agy_event(event)
        result = events[-1].get("result")
        schema.require(type(result) is dict)
        if result.get("status") != "SUCCESS" and LIMIT.search(schema.canonical(result.get("error"))):
            raise TurnFailure("paused", "provider reported a limit")
        schema.require(result.get("status") == "SUCCESS")
        schema.require(not result.get("error") and not result.get("finished_reason"))
        response = result.get("response", "")
        schema.require(type(response) is str)
        if "structured_output" in result:
            value = result["structured_output"]
            schema.require(type(value) is dict)
            if response.strip():
                schema.require(schema.canonical(schema.decode(response)) == schema.canonical(value))
        else:
            value = schema.decode(response)
        candidates.append(value)
    schema.require(len(candidates) == 1 and type(candidates[0]) is dict)
    return candidates[0]


def stop(proc):
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except ProcessLookupError:
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            return False
        return True
    except OSError:
        return False
    try:
        proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    except OSError:
        return False
    try:
        proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        return False
    return True


def exchange(args, cwd, wire):
    deadline = time.monotonic() + TIMEOUT
    proc = subprocess.Popen(
        args, cwd=cwd, env=child_env(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, start_new_session=True, bufsize=0,
    )
    output, error = bytearray(), bytearray()
    offset = 0
    line_length = 0
    line_count = 0
    try:
        with selectors.DefaultSelector() as selector:
            for stream, event in ((proc.stdin, selectors.EVENT_WRITE), (proc.stdout, selectors.EVENT_READ),
                                  (proc.stderr, selectors.EVENT_READ)):
                os.set_blocking(stream.fileno(), False)
                selector.register(stream, event)
            while selector.get_map():
                wait = deadline - time.monotonic()
                if wait <= 0:
                    raise subprocess.TimeoutExpired(args, TIMEOUT)
                for key, _ in selector.select(wait):
                    stream = key.fileobj
                    if stream is proc.stdin:
                        try:
                            offset += os.write(key.fd, wire[offset:offset + 16384])
                        except BrokenPipeError:
                            offset = -1
                        if offset == len(wire) or offset == -1:
                            selector.unregister(stream)
                            stream.close()
                    else:
                        chunk = os.read(key.fd, 65536)
                        if not chunk:
                            selector.unregister(stream)
                            stream.close()
                            continue
                        target, maximum = (output, STDOUT) if stream is proc.stdout else (error, STDERR)
                        if stream is proc.stdout:
                            parts = chunk.split(b"\n")
                            line_count += len(parts) - 1
                            if (line_count > 2048 or line_length + len(parts[0]) > LINE
                                    or any(len(line) > LINE for line in parts[1:])):
                                raise TurnFailure("invalid_output", "provider event budget exceeded")
                            line_length = len(parts[-1]) if len(parts) > 1 else line_length + len(parts[0])
                        target.extend(chunk)
                        if len(target) > maximum:
                            raise TurnFailure("invalid_output", "provider output budget exceeded")
        code = proc.wait(timeout=max(0, deadline - time.monotonic()))
        if code and LIMIT.search(error + output):
            raise TurnFailure("paused", "provider reported a limit")
        if code:
            raise TurnFailure("blocked", "isolated provider invocation failed")
        if offset != len(wire):
            raise TurnFailure("invalid_output", "provider did not read the complete input")
        return bytes(output)
    except subprocess.TimeoutExpired:
        if not stop(proc):
            raise TurnFailure("uncertain", "provider termination unconfirmed") from None
        raise TurnFailure("failed", "timeout") from None
    except BaseException:
        if not stop(proc):
            raise TurnFailure("uncertain", "provider termination unconfirmed") from None
        raise
    finally:
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            stream.close()


def run_structured(role, spec, prompt, root):
    payload = schema.canonical(prompt)
    wire = payload if spec["agent"] == "codex" else schema.canonical(
        dict(event="user", message={"content": payload.decode("utf-8")})
    )
    wire += b"\n"
    if len(wire) > WIRE:
        raise TurnFailure("blocked", "structured input budget exceeded")
    with tempfile.TemporaryDirectory(prefix="devctl-turn-") as cwd:
        location = Path(cwd).resolve()
        if any(location.is_relative_to(Path(base).resolve()) for base in (root, ROOT, STATE)) or any(
            (p / ".git").exists() for p in location.parents
        ):
            raise TurnFailure("blocked", "isolated working directory unavailable")
        output = exchange(args_for(role, spec, cwd), cwd, wire)
    return parse_events(output, spec["agent"])
