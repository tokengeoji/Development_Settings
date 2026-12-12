"""Small, private Markdown notes. Search caches scoped word hashes, never conversations."""

import datetime as dt
import json
import os
import re
import secrets
import stat
import unicodedata

from .core import STATE, branch_key, fingerprint, locked, workspace, write
from .privacy import BLOCK
from .settings import ID

VAULT = STATE / "vault"
TYPES = ("preference", "decision", "convention", "fix", "checkpoint")
SENSITIVE = re.compile(
    r"(?i)\b(?:token|authorization|password|passwd|private[_ -]?key|api[_ -]?key|secret|cookie|credential|session[_-]?id)\b"
    r"|비밀번호|인증키|비밀키|계정명|전화번호|토큰\s*[:=]|[\w+/-]{35,}|[\w-]+://|(?:\d[ -]?){10,}"
    r"|(?:^|\s)(?:/[^ ]+|[a-z]:[\\/])|(?:user|assistant|system|developer)\s*:|[\x00-\x1f\x7f]"
)
LINK = re.compile(r"\[\[([a-f0-9]{16})(?:\|[^\]]*)?\]\]")
FIELDS = ("goal", "progress", "evidence", "next")
STOP = set(
    "the and for this that with from please into verify check review task use 해줘 확인 검증 작업 관련 대한 다시 주세요".split()
)


def require(ok):
    if not ok:
        raise ValueError("unsafe or invalid memory item")


def clean(value, length=320):
    require(isinstance(value, str))
    value = unicodedata.normalize("NFKC", value).strip()
    scrubbed = LINK.sub(lambda match: match.group(0).replace(match[1], "note"), value)
    require(0 < len(value) <= length and not BLOCK.search(scrubbed) and not SENSITIVE.search(scrubbed))
    require(not any(unicodedata.category(ch) == "Cf" for ch in value))
    return value


def words(text):
    for word in re.findall(r"[a-z0-9가-힣]+", text.lower()):
        if re.search("[가-힣]", word):
            word = re.sub(r"(?:에서|으로|에게|하고|관련|에는|은|는|이|가|을|를|의|와|과|에)$", "", word)
        if len(word) >= 2 and word not in STOP and not word.isdigit():
            yield word


def safe(path):
    require(path.is_relative_to(VAULT) and path.resolve() == path.absolute() and not path.is_symlink())
    if path.exists():
        st = path.lstat()
        require(
            st.st_uid == os.getuid()
            and (stat.S_ISDIR(st.st_mode) or (stat.S_ISREG(st.st_mode) and st.st_nlink == 1))
        )
    return path


def directory(scope):
    require(scope == "user" or ID.fullmatch(scope))
    safe(VAULT)
    require(not any((p / ".git").exists() for p in (VAULT, *VAULT.parents)))
    folder = safe(VAULT / scope)
    require(not (folder / ".git").exists())
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    return folder


def load(path, limit):
    with os.fdopen(os.open(safe(path), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        st = os.fstat(stream.fileno())
        require(stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and st.st_size <= limit)
        return stream.read(limit + 1).decode("utf-8")


def validate(note, scope):
    require(
        set(note)
        == {
            "id",
            "type",
            "date",
            "source",
            "terms",
            "valid",
            "supersedes",
            "branch",
            "run",
            "title",
            "body",
            "evidence",
        }
    )
    require(ID.fullmatch(note["id"]) and note["type"] in TYPES)
    require((note["type"] == "preference") == (scope == "user"))
    require(type(note["valid"]) is bool and type(note["terms"]) is list and len(note["terms"]) <= 8)
    require(dt.datetime.fromisoformat(note["date"]).tzinfo is not None)
    for field in ("supersedes", "branch", "run"):
        require(note[field] is None or ID.fullmatch(note[field]))
    require((note["type"] == "checkpoint") == bool(note["branch"] and note["run"]))
    for term in note["terms"]:
        clean(term, 40)
    for field, size in (
        ("title", 110 if note["type"] == "checkpoint" else 80),
        ("source", 60),
        ("body", 550),
    ):
        require(clean(note[field], size) == note[field])
    require(isinstance(note["evidence"], str))
    if note["evidence"] or note["type"] in ("fix", "checkpoint"):
        clean(note["evidence"], 140)
    return note


def parse(folder, key):
    require(ID.fullmatch(key))
    raw = load(folder / (key + ".md"), 6000)
    meta, title, body = raw.strip().split("\n", 2)
    require(meta.startswith("<!-- ") and meta.endswith(" -->") and title.startswith("# "))
    note = json.loads(meta[5:-4])
    require(note["id"] == key)
    return validate(dict(note, title=title[2:], body=body.strip()), folder.name)


def store(
    scope,
    kind,
    title,
    body,
    terms=(),
    source="explicit",
    evidence="",
    supersedes=None,
    branch=None,
    run=None,
):
    folder = directory(scope)
    key = secrets.token_hex(8)
    if supersedes:
        require(parse(folder, supersedes)["type"] == kind)
    meta = dict(
        id=key,
        type=kind,
        date=dt.datetime.now(dt.timezone.utc).isoformat(),
        source=clean(source, 60),
        terms=[clean(t, 40) for t in terms],
        valid=True,
        evidence=clean(evidence, 140) if evidence else "",
        supersedes=supersedes,
        branch=branch,
        run=run,
    )
    title, body = clean(title, 110 if kind == "checkpoint" else 80), clean(body, 550)
    validate(dict(meta, title=title, body=body), scope)
    raw = "<!-- " + json.dumps(meta, ensure_ascii=False) + " -->\n# " + title + "\n\n" + body + "\n"
    write(safe(folder / (key + ".md")), raw.encode())
    return key


def note_index(folder):
    # Local, rebuildable metadata. Never reread unchanged Markdown for a query.
    index = safe(folder / ".index.json")
    try:
        old = json.loads(load(index, 8_000_000)) if index.exists() else {}
        if not isinstance(old, dict):
            old = {}
    except (ValueError, OSError):
        old = {}
    entries = {}
    for path in folder.glob("*.md"):
        key = path.stem
        if not ID.fullmatch(key):
            continue
        try:
            st = safe(path).stat()
            stamp = [st.st_mtime_ns, st.st_ctime_ns, st.st_size, st.st_ino]
            if old.get(key, {}).get("stamp") == stamp:
                entries[key] = old[key]
                continue
            n = parse(folder, key)
            tokens = set(words(" ".join([n["title"], *n["terms"], n["body"]])))
            entries[key] = dict(
                stamp=stamp,
                tokens=sorted(fingerprint(folder.name + w) for w in tokens),
                topic=fingerprint(n["type"] + n["title"].casefold()),
                date=n["date"],
                type=n["type"],
                branch=n["branch"],
                run=n["run"],
                valid=n["valid"],
                supersedes=n["supersedes"],
            )
        except (ValueError, OSError, TypeError, AttributeError, KeyError):
            continue
    if entries != old:
        write(index, entries)
    return entries


def visible(folder, branch, run=None):
    entries = note_index(folder)
    replaced = {e["supersedes"] for e in entries.values()}
    seen = set()
    for key, e in sorted(entries.items(), key=lambda x: x[1]["date"], reverse=True):
        if not e["valid"] or key in replaced:
            continue
        if e["type"] == "checkpoint":
            if branch != e["branch"] or run and e["run"] != run:
                continue
            topic = e["run"]
        else:
            topic = e["topic"]
        if topic not in seen:
            seen.add(topic)
            yield key, e


def snippet(folder, key):
    note = parse(folder, key)
    require(note["valid"] and (not note["branch"] or note["branch"] == branch_key()))
    output = {
        k: v
        for k, v in note.items()
        if k in ("id", "title", "type", "date", "source", "body", "evidence", "run") and v
    }

    if note["type"] == "checkpoint":
        progress, sep, next_step = note["body"].removeprefix("Progress — ").partition(" · Next — ")
        if sep:
            output.update(goal=output.pop("title"), progress=progress, next=next_step)
            output.pop("body")
    return output


def recall(query="", *, key=None, resume=False, run=None):
    project, branch = workspace()[0], branch_key()
    ranked, available = [], {}
    from .controller import database

    busy = {job.get("run") for job in database()["active"].values()}
    for scope in (project, "user"):
        folder = directory(scope)
        terms = {fingerprint(scope + w) for w in words(query)}
        for token, e in visible(folder, branch, run):
            if e["run"] and e["run"] in busy and run != e["run"]:
                continue
            available[token] = folder
            count = len(terms.intersection(e["tokens"]))
            if key:
                if token == key:
                    return [snippet(folder, key)]
            elif resume and e["type"] == "checkpoint" or not resume and count:
                ranked.append((count, e["type"] in ("decision", "preference"), e["date"], token))
    if key:
        raise ValueError("no active note in scope")
    result = []
    candidates = [row[-1] for row in sorted(ranked, reverse=True)]
    linked = []

    def add(token):
        if len(result) >= 3 or token not in available or any(x["id"] == token for x in result):
            return
        item = snippet(available[token], token)
        if "body" in item:
            item["body"] = LINK.sub(
                lambda m: m.group(0) if m[1] in available else "[unavailable]", item["body"]
            )
        if len(encode([*result, item])) <= 1500:
            result.append(item)

    for token in candidates:
        add(token)
        if len(result) == 3 or resume:
            break
    if not resume:
        for item in list(result):
            linked.extend(LINK.findall(item.get("body", "")))
        for token in linked:
            add(token)
    return result


def encode(notes):
    return json.dumps(notes, ensure_ascii=False, separators=(",", ":"))


def checkpoint(data, project, branch, run, source):
    require(ID.fullmatch(project) and ID.fullmatch(branch) and ID.fullmatch(run))
    require(set(data) == set(FIELDS))
    fields = {k: clean(data[k], 110) for k in FIELDS}
    return store(
        project,
        "checkpoint",
        fields["goal"],
        "Progress — " + fields["progress"] + " · Next — " + fields["next"],
        evidence=fields["evidence"],
        source=source,
        branch=branch,
        run=run,
    )


def complete(job, state, answer):
    if not job.get("memory"):
        return
    with locked("memory"):
        folder = directory(job["project"])
        if any(e["type"] == "checkpoint" for _, e in visible(folder, job["branch"], job["run"])):
            return
        if state == "succeeded":
            for line in reversed(answer.splitlines()):
                if line.startswith("DEVCTL_HANDOFF "):
                    try:
                        checkpoint(
                            json.loads(line.split(" ", 1)[1]),
                            job["project"],
                            job["branch"],
                            job["run"],
                            "worker report · " + job["agent"],
                        )
                        return
                    except (ValueError, TypeError, KeyError):
                        break
        checkpoint(
            dict(
                goal=job["kind"],
                progress=state,
                evidence="controller state only",
                next="Check current files and verify before continuing",
            ),
            job["project"],
            job["branch"],
            job["run"],
            "controller",
        )


def operate(args, cfg, payload):
    project, branch = workspace()[0], branch_key()
    action = args.action
    if not cfg.get("memory", True) and action not in ("status", "path", "forget"):
        raise ValueError("memory is disabled")
    if args.run:
        require(ID.fullmatch(args.run))
    with locked("memory"):
        if action == "path":
            return str(safe(VAULT))
        if action == "status":
            return dict(
                enabled=cfg.get("memory", True),
                project=project,
                branch=branch,
                counts={
                    scope: len(list(visible(directory(scope), branch))) for scope in (project, "user")
                },
            )
        if action == "forget":
            require(not os.getenv("DEVCTL_WORKER") and not os.getenv("ORCA_DISPATCH_ID"))
            for scope in (project, "user"):
                folder = directory(scope)
                if args.index:
                    safe(folder / ".index.json").unlink(missing_ok=True)
                elif args.value and ID.fullmatch(args.value):
                    target = safe(folder / (args.value + ".md"))
                    if target.is_file():
                        target.unlink()
                        safe(folder / ".index.json").unlink(missing_ok=True)
                        return "forgotten"
            if args.index:
                return "index removed"
            raise ValueError("unknown note")
        if action == "add":
            require(not os.getenv("DEVCTL_WORKER") and not os.getenv("ORCA_DISPATCH_ID"))
            kind = args.type
            require(kind in TYPES[:-1])
            return dict(
                id=store(
                    "user" if kind == "preference" else project,
                    kind,
                    args.title,
                    payload,
                    args.terms,
                    evidence=args.evidence,
                    supersedes=args.supersedes,
                )
            )
        if action == "checkpoint":
            require(args.run or not (os.getenv("DEVCTL_WORKER") or os.getenv("ORCA_DISPATCH_ID")))
            run = args.run or secrets.token_hex(8)
            source = "explicit"
            if args.run:
                from .controller import database

                job = next((j for j in database()["active"].values() if j.get("run") == run), None)
                require(
                    job
                    and job["project"] == project
                    and job.get("branch") == branch
                    and job.get("memory")
                )
                source = "worker report · " + job["agent"]
            return dict(id=checkpoint(json.loads(payload), project, branch, run, source), run=run)
        if action == "read":
            require(ID.fullmatch(args.value or ""))
            return recall(key=args.value)
        return recall(args.value or payload, resume=action == "resume", run=args.run)
