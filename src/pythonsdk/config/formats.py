"""Decode and encode the three plain config formats: dotenv, JSON, YAML."""

from __future__ import annotations

import json
import os
import re

import yaml

_ENV_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")


def parse_env(data: str) -> dict[str, str]:
    """Decode a dotenv document into a flat map; malformed lines are skipped."""
    out: dict[str, str] = {}
    for raw in data.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = _ENV_LINE.match(line)
        if not m:
            continue
        key, value = m.group(1), m.group(2).strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        out[key] = value
    return out


def _render_env_value(v) -> str:
    if isinstance(v, str):
        if any(c in v for c in " \t#\"'"):
            return '"' + v.replace('"', '\\"') + '"'
        return v
    if isinstance(v, bool):
        return "true" if v else "false"
    return json.dumps(v)


def write_env(path: str, m: dict) -> None:
    """Encode a flat map as dotenv, keys sorted, file mode 0600."""
    body = "".join(f"{k}={_render_env_value(m[k])}\n" for k in sorted(m))
    _write_private(path, body)


def _scan(s: str, visit) -> str:
    """Copy s, calling visit(i) outside string literals; visit returns the index
    of the last character it consumed, or -1 to copy s[i] as is."""
    out = []
    i = 0
    while i < len(s):
        if s[i] == '"':
            start = i
            i += 1
            while i < len(s) and s[i] != '"':
                i += 2 if s[i] == "\\" else 1
            out.append(s[start : i + 1])
        else:
            end = visit(i)
            if end == -1:
                out.append(s[i])
            else:
                i = end
        i += 1
    return "".join(out)


_TRAILING_CLOSE = re.compile(r"\s*[}\]]")


def to_json(data: str) -> str:
    """Strip JSONC down to JSON: // and /* */ comments and trailing commas go,
    string contents stay untouched. Mirrors gosdk encode.ToJSON."""

    def comment(i: int) -> int:
        if data[i] != "/":
            return -1
        if data[i + 1 : i + 2] == "/":
            nl = data.find("\n", i)
            return len(data) if nl == -1 else nl - 1
        if data[i + 1 : i + 2] == "*":
            end = data.find("*/", i + 2)
            return len(data) if end == -1 else end + 1
        return -1

    plain = _scan(data, comment)
    return _scan(plain, lambda i: i if plain[i] == "," and _TRAILING_CLOSE.match(plain, i + 1) else -1)


def parse_json(data: str) -> dict:
    """Decode a settings document; JSONC (comments, trailing commas) accepted."""
    text = to_json(data)
    return json.loads(text) if text.strip() else {}


def write_json(path: str, m: dict) -> None:
    _write_private(path, json.dumps(m, indent=2, ensure_ascii=False) + "\n")


def parse_yaml(data: str) -> dict:
    return yaml.safe_load(data) or {}


def write_yaml(path: str, m: dict) -> None:
    _write_private(path, yaml.safe_dump(m, allow_unicode=True, sort_keys=True))


def _write_private(path: str, body: str) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(body)
