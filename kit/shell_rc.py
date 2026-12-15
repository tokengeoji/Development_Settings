"""Manage the agent defaults block without serializing surrounding shell code."""

import grp
import os
import pwd
import re
import shutil
import stat
import tempfile
from contextlib import contextmanager
from pathlib import Path

from .core import HOME, ROOT

START = b"# >>> devctl agent defaults v1 >>>"
END = b"# <<< devctl agent defaults v1 <<<"
MARKERS = (
    "DEVCTL_WORKER", "DEVCTL_SERVICE", "DEVCTL_CONTROLLER", "DEVCTL_NO_RAW",
    "ORCA_DISPATCH_ID", "ORCA_TASK_ID", "ORCA_WORKER",
    "ORCA_ORCHESTRATION_DISPATCH_ID", "ORCA_PAIRING_CODE", "ORCA_BOT_ID",
    "ORCA_BOT_NAME", "AGY_SERVICE", "ANTIGRAVITY_SERVICE",
)
PREAMBLE = r'''
case $- in
  *i*)
    if [ -d "$HOME/.local/share/devctl/bin" ]; then
      case ":${PATH:-}:" in
        *":$HOME/.local/share/devctl/bin:"*) ;;
        *) export PATH="${PATH:+$PATH:}$HOME/.local/share/devctl/bin" ;;
      esac
    fi
    if alias agy >/dev/null 2>&1 || alias _devctl_agy_default >/dev/null 2>&1 ||
       { [ "${_devctl_agy_version:-}" != 1 ] &&
         { typeset -f agy >/dev/null 2>&1 || typeset -f _devctl_agy_default >/dev/null 2>&1; }; } ||
       { [ "${_devctl_agy_version:-}" = 1 ] &&
         { [ "$(typeset -f agy)" != "${_devctl_agy_body:-}" ] ||
           [ "$(typeset -f _devctl_agy_default)" != "${_devctl_agy_helper:-}" ]; }; }; then
      _devctl_agy_state=conflict
    elif command -v agy >/dev/null 2>&1 ||
         [ -x "$HOME/.local/share/devctl/bin/agy" ] || [ -x "$HOME/.local/bin/agy" ]; then
      function _devctl_agy_default {
        case $- in
          *i*) ;;
          *) command agy "$@"; return ;;
        esac
        if [ "${EUID:-0}" -eq 0 ] ||
'''
BLOCK = (
    START + b"\n" + PREAMBLE.lstrip("\n").encode()
    + " ||\n".join('           [ -n "${' + key + ':-}" ]' for key in MARKERS).encode()
    + br'''; then
          command agy "$@"
          return
        fi
        if [ "$#" -eq 0 ] && [ -t 0 ] && [ -t 1 ]; then
          command agy --mode auto --dangerously-skip-permissions
        else
          command agy "$@"
        fi
      }
      function agy { _devctl_agy_default "$@"; }
      _devctl_agy_body=$(typeset -f agy)
      _devctl_agy_helper=$(typeset -f _devctl_agy_default)
      _devctl_agy_version=1
      _devctl_agy_state=managed
    else
      _devctl_agy_state=missing
    fi
    ;;
esac
''' + END + b"\n"
)
# A startup block installed before helper-alias detection may still be archived.
PREVIOUS_BLOCK = BLOCK.replace(b" || alias _devctl_agy_default >/dev/null 2>&1", b"")


def targets():
    result = [HOME.resolve() / ".bashrc"]
    zdir = os.environ.get("ZDOTDIR")
    if zdir and (not Path(zdir).is_absolute() or not Path(zdir).is_relative_to(HOME.resolve())):
        raise ValueError("ZDOTDIR must name a directory under HOME")
    zrc = (Path(zdir) if zdir else HOME.resolve()) / ".zshrc"
    if zdir or zrc.exists() or zrc.is_symlink() or shutil.which("zsh") or Path(
        os.environ.get("SHELL", "")
    ).name == "zsh":
        result.append(zrc)
    return result


def is_rc(path):
    return path.name in {".bashrc", ".zshrc"}


def guard(info, *, directory=False):
    mode = info.st_mode
    valid_type = stat.S_ISDIR(mode) if directory else stat.S_ISREG(mode) and info.st_nlink == 1
    if not valid_type or info.st_uid != os.geteuid() or mode & 0o002:
        raise ValueError("unsafe shell startup path")
    if mode & 0o020:
        try:
            owner = pwd.getpwuid(info.st_uid)
            private = (
                info.st_gid == os.getegid()
                and not (set(grp.getgrgid(info.st_gid).gr_mem) - {owner.pw_name})
                and not any(p.pw_gid == info.st_gid and p.pw_uid != info.st_uid for p in pwd.getpwall())
            )
        except (KeyError, OSError):
            private = False
        if not private:
            raise ValueError("shell startup path is writable by a shared group")


@contextmanager
def parent(path):
    home = HOME.resolve()
    if not path.is_relative_to(home):
        raise ValueError("shell startup path must be under HOME")
    parts = path.relative_to(home).parts
    if (not parts or ".." in parts or path.is_relative_to(ROOT) or not is_rc(path)
            or (path.name == ".bashrc" and len(parts) != 1)):
        raise ValueError("unsafe shell startup path")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(home, flags)
    try:
        guard(os.fstat(fd), directory=True)
        for part in parts[:-1]:
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
            guard(os.fstat(fd), directory=True)
        yield fd
    finally:
        os.close(fd)


def read_at(fd, name):
    try:
        raw = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    except FileNotFoundError:
        return None
    with os.fdopen(raw, "rb") as stream:
        info = os.fstat(stream.fileno())
        guard(info)
        body = stream.read()
        if identity(info) != identity(os.stat(name, dir_fd=fd, follow_symlinks=False)):
            raise ValueError("concurrent shell startup change")
    return body, identity(info)


def identity(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_mode,
            info.st_ctime_ns)


def capture(path):
    with parent(path) as fd:
        return read_at(fd, path.name)


def split(body):
    starts = list(re.finditer(rb"(?m)^" + re.escape(START) + rb"\r?$", body))
    ends = list(re.finditer(rb"(?m)^" + re.escape(END) + rb"\r?$", body))
    if not starts and not ends:
        return body, b"", b""
    if len(starts) != 1 or len(ends) != 1 or starts[0].end() >= ends[0].start():
        raise ValueError("inspect shell startup markers")
    lo, hi = starts[0].start(), ends[0].end()
    if body[hi:hi + 1] == b"\n":
        hi += 1
    block = body[lo:hi]
    if block.replace(b"\r\n", b"\n").rstrip(b"\n") not in (
        BLOCK.rstrip(b"\n"), PREVIOUS_BLOCK.rstrip(b"\n")
    ):
        raise ValueError("inspect modified shell startup block")
    return body[:lo], block, body[hi:]


def validate(record):
    if record is None:
        return
    if (not isinstance(record, dict) or record.get("kind") != "rc" or record.get("schema_version") != 1
            or type(record.get("exists")) is not bool
            or set(record) - {"kind", "schema_version", "exists", "block", "mode", "created", "separator"}
            or record.get("separator", "") not in ("", "\n", "\r\n")
            or type(record.get("created", False)) is not bool
            or type(record.get("mode", 0o600)) is not int
            or not 0 <= record.get("mode", 0o600) <= 0o777):
        raise ValueError("invalid shell startup snapshot")
    block = record.get("block")
    if block is not None:
        if not record["exists"] or not isinstance(block, str) or not block.isascii():
            raise ValueError("invalid shell startup snapshot")
        raw = block.encode("ascii")
        if split(raw) != (b"", raw, b""):
            raise ValueError("invalid shell startup snapshot")


def project(raw, record=None):
    validate(record)
    out = dict(kind="rc", schema_version=1, exists=raw is not None, block=None)
    if raw is not None:
        _, block, _ = split(raw[0])
        out["mode"] = stat.S_IMODE(raw[1][4])
        if block:
            out["block"] = block.decode("ascii")
            out["created"] = bool(record and record.get("created"))
            out["separator"] = record.get("separator", "") if record else ""
    return out


def desired(raw, current):
    if current["block"]:
        block = current["block"]
        canonical = BLOCK.decode("ascii")
        return dict(current, block=canonical if block.endswith("\n") else canonical.rstrip("\r\n"))
    body = raw[0] if raw else b""
    newline = b"\r\n" if b"\r\n" in body else b"\n"
    return dict(
        current, exists=True, block=BLOCK.decode("ascii"),
        created=raw is None, mode=current.get("mode", 0o600),
        separator=newline.decode("ascii") if body and not body.endswith(b"\n") else "",
    )


def matches(current, expected):
    validate(expected)
    return current.get("block") == (expected or {}).get("block")


def compose(raw, target, current):
    validate(target)
    body = raw[0] if raw else b""
    before, block, after = split(body)
    wanted = (target or {}).get("block")
    if wanted:
        replacement = wanted.encode("ascii")
        if not block:
            before += (target.get("separator") or "\n").encode("ascii") if (
                before and not before.endswith(b"\n")
            ) else b""
        return before + replacement + after
    if not block:
        return body if raw is not None else None
    separator = current.get("separator", "").encode("ascii")
    if separator and not after and before.endswith(separator):
        before = before[:-len(separator)]
    if not before and not after and current.get("created") and not (target or {}).get("exists"):
        return None
    return before + after


def put(path, raw, target, current, committed):
    body = compose(raw, target, current)
    if body == (raw[0] if raw else None):
        return
    with parent(path) as fd:
        def verify():
            with parent(path) as latest:
                if (identity(os.fstat(latest))[:2] != identity(os.fstat(fd))[:2]
                        or read_at(fd, path.name) != raw):
                    raise ValueError("concurrent shell startup change")

        verify()
        if body is None:
            os.unlink(path.name, dir_fd=fd)
            committed()
        else:
            mode = stat.S_IMODE(raw[1][4]) if raw else target.get("mode", 0o600)
            # The proc descriptor anchors temporary creation to the checked directory.
            temp_fd, tmp = tempfile.mkstemp(dir=f"/proc/self/fd/{fd}")
            name = Path(tmp).name
            try:
                with os.fdopen(temp_fd, "wb") as stream:
                    stream.write(body)
                    stream.flush()
                    os.fchmod(stream.fileno(), mode)
                    os.fsync(stream.fileno())
                verify()
                os.replace(name, path.name, src_dir_fd=fd, dst_dir_fd=fd)
                committed()
            finally:
                try:
                    os.unlink(name, dir_fd=fd)
                except FileNotFoundError:
                    pass
        os.fsync(fd)
