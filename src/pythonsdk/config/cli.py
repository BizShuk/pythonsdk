"""The "config" subcommand, the Python port of gosdk/cmd ConfigCmd.

Nothing runs on import. The hosting service dispatches to it from its own
entry point after config.default():

    import sys
from datetime import datetime, timezone
    from importlib.resources import files
    from pythonsdk import config
    from pythonsdk.config import cli

    def main() -> None:
        cli.register_default("settings.json", files("mysvc").joinpath("example/settings.example.json").read_bytes())
        config.default(app_name="mysvc")
        if sys.argv[1:2] == ["config"]:
            sys.exit(cli.run_config(sys.argv[2:]))
        ...

    mysvc config                          merged view, each value with its source
    mysvc config --files                  files searched and where each resolved
    mysvc config --update a.b=1 --delete c [--file settings.json] [--local]
    mysvc config default [--file F] [--force] [--dry-run] [--local]
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import shutil
import sys
from datetime import datetime, timezone
from typing import TextIO

from . import config as _config
from . import formats

LOCAL_SETTINGS_FILE = "settings.local.json"

# The plain-text files this command may write; vault files need the vault tooling.
WRITABLE_FILES = [
    "config.yaml",
    "config.local.yaml",
    "settings.json",
    "settings.local.json",
    ".env",
    ".env.local",
]

_FORMATS = {
    "yaml": (formats.parse_yaml, formats.write_yaml),
    "json": (formats.parse_json, formats.write_json),
    "env": (formats.parse_env, formats.write_env),
}


def _format_of(name: str) -> str:
    if name.endswith(".yaml"):
        return "yaml"
    if name.endswith(".json"):
        return "json"
    return "env"


class ConfigError(Exception):
    """A user-facing failure of the config command."""


# ------------------------------------------------------------------ defaults

_registered: dict[str, tuple[str, str]] = {}  # name -> (content, origin)


def _check_default(name: str, content: bytes | str) -> str:
    if name not in WRITABLE_FILES:
        raise ValueError(f"cannot register a default for {name}: not one of {', '.join(WRITABLE_FILES)}")
    text = content.decode("utf-8") if isinstance(content, bytes) else content
    _FORMATS[_format_of(name)][0](text)  # reject content the loader could not read
    return text


def _caller_origin() -> str:
    f = sys._getframe(2)  # 0 = here, 1 = register_default, 2 = its caller
    return f"{f.f_code.co_filename}:{f.f_lineno}"


def register_default(name: str, content: bytes | str) -> None:
    """Register the default content for one config file (normally config/example/*).

    A second registration of the same file is an error: two modules disagreeing
    about a default is a conflict only the host can settle; use set_default to
    override deliberately.
    """
    text = _check_default(name, content)
    if name in _registered:
        raise ValueError(
            f"default config for {name} already registered at {_registered[name][1]}: "
            "use set_default to override it deliberately"
        )
    _registered[name] = (text, _caller_origin())


def set_default(name: str, content: bytes | str) -> None:
    """Register default content, replacing any earlier registration (last writer wins)."""
    _registered[name] = (_check_default(name, content), _caller_origin())


def registered_defaults() -> list[str]:
    return sorted(_registered)


# ---------------------------------------------------------------- dispatcher


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="config", description="Show and modify application configuration.")
    p.add_argument("--source", action="store_true", help="list the values each key overrode")
    p.add_argument("--files", action="store_true", help="list the config files searched and where each resolved")
    p.add_argument("--update", action="append", default=[], metavar="a.b=value", help="set a field (repeatable)")
    p.add_argument("--add", action="append", default=[], metavar="a.b=value", help="alias for --update")
    p.add_argument("--delete", action="append", default=[], metavar="a.b", help="remove a field (repeatable)")
    p.add_argument("--append", action="append", default=[], metavar="a.b=value",
                   help="append a string element to an array field (repeatable; not for .env)")
    p.add_argument("--remove-from", action="append", default=[], metavar="a.b=value",
                   help="remove the first matching element from an array field (repeatable; not for .env)")
    p.add_argument("--file", default=LOCAL_SETTINGS_FILE, help="file to write: " + ", ".join(WRITABLE_FILES))
    p.add_argument("--local", action="store_true", help="write to the working directory instead of the app config dir")
    return p


def _default_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="config default", description="Write the application's default configuration.")
    p.add_argument("--file", help="write only this file (default: every registered one)")
    p.add_argument("--force", action="store_true", help="replace an existing file instead of merging")
    p.add_argument("--dry-run", action="store_true", help="report what would happen without writing")
    p.add_argument("--local", action="store_true", help="write to the working directory instead of the app config dir")
    return p


def run_config(argv: list[str], stdout: TextIO | None = None, stderr: TextIO | None = None) -> int:
    """Run the config command with argv (after "config"); returns an exit code."""
    stdout = stdout or sys.stdout
    stderr = stderr or sys.stderr
    try:
        if argv[:1] == ["default"]:
            a = _default_parser().parse_args(argv[1:])
            out = _run_default(a.file, a.force, a.dry_run, a.local)
        else:
            a = _parser().parse_args(argv)
            updates = a.update + a.add
            if not (updates or a.delete or a.append or a.remove_from):
                out = _render_sources() if a.files else _render_show(a.source)
            else:
                out = _apply(updates, a.delete, a.append, a.remove_from, a.file, a.local)
    except ConfigError as e:
        stderr.write(f"config: {e}\n")
        return 1
    except SystemExit as e:  # argparse: --help or bad flags
        return int(e.code or 0)
    stdout.write(out)
    return 0


# ---------------------------------------------------------------------- show


def _flatten(m: dict, prefix: str = "", out: dict | None = None) -> dict:
    out = {} if out is None else out
    for k, v in m.items():
        key = prefix + k
        if isinstance(v, dict) and v:
            _flatten(v, key + ".", out)
        else:
            out[key] = v
    return out


def _fmt(v) -> str:
    return v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)


def _table(rows: list[list[str]]) -> str:
    widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    lines = ["  ".join(c if i == len(r) - 1 else c.ljust(widths[i]) for i, c in enumerate(r)) for r in rows]
    return "\n".join(lines) + "\n"


def _render_show(with_overridden: bool) -> str:
    layers = [(l.path, _flatten(l.data)) for l in _config.file_layers()]
    defaults = _flatten(_config.default_values() or {})
    rows = [["KEY", "VALUE", "SOURCE"]]
    for key, value in sorted(_flatten(_config.all_settings()).items()):
        # Files beat OS env, OS env beats the default value.
        chain = []
        if key in defaults:
            chain.append(("default", defaults[key]))
        env = os.environ.get(_config.env_name(key))
        if env is not None:
            chain.append((f"env {_config.env_name(key)}", env))
        chain += [(label, vals[key]) for label, vals in layers if key in vals]
        rows.append([key, _fmt(value), chain[-1][0] if chain else "set()"])
        if with_overridden:
            for label, v in reversed(chain[:-1]):
                rows.append(["", f"  overrode {_fmt(v)}", label])
    return "(no configuration keys)\n" if len(rows) == 1 else _table(rows)


def _render_sources() -> str:
    rows = [["FILE", "LAYER", "PATH"]]
    rows += [[s.name, s.layer, s.path or "(not found)"] for s in _config.sources()]
    return _table(rows)


# --------------------------------------------------------------------- write


def _target_path(name: str, local: bool) -> str:
    if name not in WRITABLE_FILES:
        raise ConfigError(f"cannot write {name}: choose one of {', '.join(WRITABLE_FILES)}")
    base = "." if local else (_config.get_app_config_dir() or ".")
    return os.path.abspath(os.path.join(base, name))


def _read_file(path: str, name: str) -> dict:
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as fh:
        return _FORMATS[_format_of(name)][0](fh.read()) or {}


def _parse_value(raw: str):
    try:
        return json.loads(raw)
    except ValueError:
        return raw


def _split(s: str) -> tuple[str, str]:
    key, sep, raw = s.partition("=")
    if not sep or not key:
        raise ConfigError(f'expected key=value, got "{s}"')
    return key, raw


def _has_path(m: dict, key: str) -> bool:
    cur = m
    for p in key.split("."):
        if not isinstance(cur, dict) or p not in cur:
            return False
        cur = cur[p]
    return True


def _parent_of(m: dict, key: str, create: bool):
    """Walk to the parent map of key, creating missing levels; a scalar in the way is an error."""
    parts = key.split(".")
    cur = m
    for i, p in enumerate(parts[:-1]):
        if p not in cur:
            if not create:
                return None
            cur[p] = {}
        elif not isinstance(cur[p], dict):
            raise ConfigError(f"cannot use {key}: {'.'.join(parts[: i + 1])} is {_fmt(cur[p])}, not an object")
        cur = cur[p]
    return cur, parts[-1]


def _apply(updates: list[str], deletes: list[str], appends: list[str], removes: list[str], name: str, local: bool) -> str:
    """Apply every change to a copy; the file is written once, only if all succeed."""
    path = _target_path(name, local)
    flat = _format_of(name) == "env"
    if flat and (appends or removes):
        raise ConfigError(f"--append and --remove-from need an array; {name} is flat")
    data = copy.deepcopy(_read_file(path, name))
    key_of = _config.env_name if flat else (lambda k: k)
    lines = []

    for u in updates:
        key, raw = _split(u)
        value = raw if flat else _parse_value(raw)
        parent, leaf = _parent_of(data, key_of(key), True)
        verb = "updated" if leaf in parent else "added"
        parent[leaf] = value
        lines.append(f"{verb:<8}{key_of(key)} = {_fmt(value)}")
    for key in deletes:
        loc = _parent_of(data, key_of(key), False)
        if loc and loc[1] in loc[0]:
            del loc[0][loc[1]]
            lines.append(f"deleted {key_of(key)}")
        else:
            lines.append(f"absent  {key_of(key)} (nothing to delete)")
    for a in appends:
        key, value = _split(a)
        parent, leaf = _parent_of(data, key, True)
        parent.setdefault(leaf, [])
        if not isinstance(parent[leaf], list):
            raise ConfigError(f"cannot append to {key}: it is {_fmt(parent[leaf])}, not an array")
        parent[leaf].append(value)
        lines.append(f"appended {key} += {value}")
    for r in removes:
        key, value = _split(r)
        loc = _parent_of(data, key, False)
        arr = loc[0].get(loc[1]) if loc else None
        if arr is not None and not isinstance(arr, list):
            raise ConfigError(f"cannot remove from {key}: it is {_fmt(arr)}, not an array")
        idx = next((i for i, el in enumerate(arr or []) if _fmt(el) == value), -1)
        if idx == -1:
            lines.append(f"absent  {key} has no {value}")
        else:
            del arr[idx]
            lines.append(f"removed {key} -= {value}")

    os.makedirs(os.path.dirname(path), exist_ok=True)
    _FORMATS[_format_of(name)][1](path, data)
    _config.reload()

    # A file later in the chain that still sets the key hides this write.
    order = [s.name for s in _config.sources()]
    above = [l for l in _config.file_layers() if order.index(l.name) > order.index(name)]
    for key in (_split(u)[0] for u in updates + appends + removes):
        for l in above:
            if _has_path(l.data, key.lower()) or _config.env_name(key).lower() in l.data:
                lines.append(f"warning {key} is still overridden by {l.path}")
    return path + "\n" + "".join(f"  {l}\n" for l in lines)


# -------------------------------------------------------------------- backup

DEFAULT_BACKUP_KEEP = 5


def backup_file(path: str, keep: int = DEFAULT_BACKUP_KEEP) -> str:
    """Copy path to <path>.bak, first rotating an existing .bak to
    <path>.bak.<YYYYMMDD-HHMMSS> (its mtime); keep caps the total backups."""
    if not os.path.exists(path):
        return ""
    bak = path + ".bak"
    if os.path.exists(bak):
        stamp = datetime.fromtimestamp(os.path.getmtime(bak), timezone.utc).strftime("%Y%m%d-%H%M%S")
        dated = base = f"{bak}.{stamp}"
        n = 1
        while os.path.exists(dated):
            dated = f"{base}-{n}"
            n += 1
        os.rename(bak, dated)
    shutil.copy2(path, bak)

    directory = os.path.dirname(os.path.abspath(path))
    prefix = os.path.basename(bak) + "."
    dated_all = sorted(n for n in os.listdir(directory) if n.startswith(prefix))
    for old in dated_all[: max(0, len(dated_all) - (keep - 1))]:
        os.remove(os.path.join(directory, old))
    return bak


# ------------------------------------------------------------------- default


def _run_default(file: str | None, force: bool, dry_run: bool, local: bool) -> str:
    # Without an app dir the file would land in whatever cwd the operator stands in.
    if not local and not _config.get_app_config_dir():
        raise ConfigError("no app config dir: call config.default(app_name=...) first, or pass --local")
    names = [file] if file else registered_defaults()
    if not names:
        return "this application registers no default configuration\n"
    lines = []
    for name in names:
        if name not in _registered:
            registered = ", ".join(registered_defaults()) or "none"
            lines.append(f"{name}: no default registered (registered: {registered}), skipped")
            continue
        lines.append(_write_default(name, _target_path(name, local), force, dry_run))
    return "\n".join(lines) + "\n"


def _add_missing(dst: dict, seed: dict, prefix: str, added: list[str]) -> None:
    for k, v in seed.items():
        if k not in dst:
            dst[k] = v
            added.append(prefix + k)
        elif isinstance(v, dict) and isinstance(dst[k], dict):
            _add_missing(dst[k], v, f"{prefix}{k}.", added)


def _write_default(name: str, path: str, force: bool, dry_run: bool) -> str:
    content = _registered[name][0]
    mode = 0o600 if _format_of(name) == "env" else 0o644
    prefix = "(dry-run) " if dry_run else ""
    exists = os.path.exists(path)

    if not exists or force:
        verb = "replaced" if exists else "created"
        if not dry_run:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            if exists:
                backup_file(path)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(content)
            os.chmod(path, mode)
        return f"{prefix}{verb} {path}"

    parse, write = _FORMATS[_format_of(name)]
    current = _read_file(path, name)
    added: list[str] = []
    _add_missing(current, parse(content) or {}, "", added)
    if not added:
        return f"{prefix}up to date {path}"
    if not dry_run:
        backup_file(path)
        write(path, current)
        os.chmod(path, mode)
    return f"{prefix}merged {path}\n" + "\n".join(f"  added {k}" for k in added)
