"""Read and edit the top-level Codex settings on Python 3.10."""

import json
import re

VALUES = {
    "approval_policy": "never",
    "sandbox_mode": "danger-full-access",
    "web_search": "live",
}
STRING = re.compile(
    r'''(?s:"""(?:\\.|"(?!"")|[^"\\])*"{3,5}|\x27{3}.*?\x27{3,5})'''
    r'''|"(?:\\[^\r\n]|[^"\\\r\n])*"|'[^'\r\n]*' '''
    .rstrip()
)
BARE = re.compile(r"[A-Za-z0-9_-]+")
SCALAR = re.compile(
    r"(?:\d{4}-\d\d-\d\d(?:[Tt ]\d\d:\d\d:\d\d(?:\.\d+)?(?:[Zz]|[+-]\d\d:\d\d)?)?"
    r"|\d\d:\d\d:\d\d(?:\.\d+)?|true|false|[+-]?(?:inf|nan)"
    r"|0(?:x[\da-fA-F](?:_?[\da-fA-F])*|o[0-7](?:_?[0-7])*|b[01](?:_?[01])*)"
    r"|[+-]?(?:0|[1-9](?:_?\d)*)(?:\.\d(?:_?\d)*)?(?:[eE][+-]?\d(?:_?\d)*)?)"
)


def error():
    return ValueError("invalid or ambiguous Codex TOML structure")


def string(token):
    if token.startswith(("'''", '"""')):
        raise error()
    if token.startswith("'"):
        return token[1:-1]
    try:
        return json.loads(token.replace(r"\e", r"\u001b"))
    except ValueError:
        raise error() from None


def keys(text, start):
    names = []
    pos = start
    while True:
        while pos < len(text) and text[pos] in " \t":
            pos += 1
        match = STRING.match(text, pos) or BARE.match(text, pos)
        if not match:
            raise error()
        token = match[0]
        names.append(string(token) if token[0] in "\"'" else token)
        pos = match.end()
        while pos < len(text) and text[pos] in " \t":
            pos += 1
        if text[pos:pos + 1] != ".":
            return tuple(names), pos
        pos += 1


def skip_space(text, pos, multiline):
    while pos < len(text):
        char = text[pos]
        if char in (" \t\r\n" if multiline else " \t"):
            pos += 1
        elif char == "#" and multiline:
            end = text.find("\n", pos)
            pos = len(text) if end < 0 else end + 1
        else:
            break
    return pos


def value_end(text, start, depth=0):
    if depth >= 64:
        raise error()
    lead = text[start:start + 1]
    if lead in ('"', "'"):
        found = STRING.match(text, start)
        if not found:
            raise error()
        if found[0].startswith('"') and not found[0].startswith(chr(34) * 3):
            string(found[0])
        return found.end()
    if lead not in ("[", "{"):
        found = SCALAR.match(text, start)
        if not found:
            raise error()
        return found.end()
    array = lead == "["
    close = "]" if array else "}"
    pos = skip_space(text, start + 1, array)
    seen = set()
    while text[pos:pos + 1] != close:
        if not array:
            name, equal = keys(text, pos)
            if not all(name) or text[equal:equal + 1] != "=" or name in seen:
                raise error()
            seen.add(name)
            pos = skip_space(text, equal + 1, False)
        pos = skip_space(text, value_end(text, pos, depth + 1), array)
        if text[pos:pos + 1] == close:
            break
        if text[pos:pos + 1] != ",":
            raise error()
        pos = skip_space(text, pos + 1, array)
        if not array and text[pos:pos + 1] == close:
            raise error()
    return pos + 1


def scan(text):
    seen, managed = set(), {}
    pos = 0
    while pos < len(text):
        end = text.find("\n", pos)
        end = len(text) if end < 0 else end + 1
        start = pos
        while start < end and text[start] in " \t":
            start += 1
        lead = text[start:start + 1]
        if lead in ("#", "\n", "\r") or start == end:
            pos = end
            continue
        if lead == "[":
            array = text[start:start + 2] == "[["
            _, finish = keys(text, start + 1 + array)
            ending = "]]" if array else "]"
            if not text.startswith(ending, finish) or not re.fullmatch(
                r"[ \t]*(?:#[^\r\n]*)?\r?\n?", text[finish + len(ending):end]
            ):
                raise error()
            break
        name, equal = keys(text, start)
        if not all(name) or text[equal:equal + 1] != "=" or any(
            prior[:len(name)] == name or name[:len(prior)] == prior for prior in seen
        ):
            raise error()
        seen.add(name)
        first = equal + 1
        while text[first:first + 1] in (" ", "\t"):
            first += 1
        last = value_end(text, first)
        raw = text[first:last]
        rest = skip_space(text, last, False)
        if text[rest:rest + 1] not in ("", "#", "\r", "\n"):
            raise error()
        quoted = STRING.fullmatch(raw)
        if name[0] in VALUES:
            if len(name) != 1 or not quoted:
                raise error()
            managed[name[0]] = string(raw), pos, first, first + len(raw)
        newline = text.find("\n", last)
        pos = len(text) if newline < 0 else newline + 1
    return managed, pos


def parse(item):
    if item is None:
        return {}
    if "body" not in item:
        raise ValueError("unsafe Codex config")
    return {key: row[0] for key, row in scan(item["body"])[0].items()}


def merge(current, target):
    wanted = parse(target)
    parse(current)
    text = current["body"] if current else ""
    managed, boundary = scan(text)
    newline = "\r\n" if "\r\n" in text else "\n"
    additions = "".join(
        f"{key} = {json.dumps(value)}{newline}" for key, value in wanted.items()
        if key not in managed
    )
    if additions and boundary and text[boundary - 1] != "\n":
        additions = newline + additions
    body = text[:boundary] + additions + text[boundary:]
    for key, (value, line, first, last) in reversed(list(managed.items())):
        if key in wanted:
            if value != wanted[key]:
                body = body[:first] + json.dumps(wanted[key]) + body[last:]
        else:
            end = text.find("\n", last)
            end = len(text) if end < 0 else end + 1
            comment = text[last:end].lstrip(" \t")
            body = body[:line] + (comment if comment.startswith("#") else "") + body[end:]
    if target is None and not body.strip():
        return None
    result = dict(mode=(current or target)["mode"], body=body)
    parse(result)
    return result
