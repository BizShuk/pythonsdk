"""Layered configuration, the Python port of gosdk/config.

Precedence, low to high (later wins):

    default_value < OS env < config.yaml < config.local.yaml
      < settings.json < settings.local.json
      < .env < .env.vault < .env.local.vault < .env.local

Files beat OS env; env only fills keys no file sets. Keys are case-insensitive
(stored lower-case) and nested keys use dots: ``get("server.port")``. The env
name for a key is ``env_name(key)``: ``server.port`` -> ``SERVER_PORT``.
"""

from __future__ import annotations

import copy
import json
import logging
import os
import threading
from dataclasses import dataclass

from . import formats, vault

log = logging.getLogger(__name__)

LAYER_DEFAULT = "default"
VAULT_PASSWORD_ENV = "VAULT_PASSWORD"
VAULT_TOKEN_ENV = "VAULT_TOKEN"
VAULT_FILE = ".env.vault"
VAULT_LOCAL_FILE = ".env.local.vault"

PROFILE_KEY = "PROFILE"
PROFILE_PRODUCTION = "production"
PROFILE_PRODUCTION_SHORT = "prod"


@dataclass(frozen=True)
class Source:
    layer: str  # env | yaml | json | vault
    name: str  # file name as searched
    path: str  # resolved absolute path, "" when not found


# Every file the loader merges, lowest precedence first.
_SOURCE_CATALOG = [
    ("yaml", "config.yaml"),
    ("yaml", "config.local.yaml"),
    ("json", "settings.json"),
    ("json", "settings.local.json"),
    ("env", ".env"),
    ("vault", VAULT_FILE),
    ("vault", VAULT_LOCAL_FILE),
    ("env", ".env.local"),
]
_ALTERNATES = {"config.yaml": "config.yml", "config.local.yaml": "config.local.yml"}

KNOWN_CONFIG_FILES = frozenset(
    [n for _, n in _SOURCE_CATALOG] + list(_ALTERNATES.values())
)

_lock = threading.RLock()
_app_name = ""
_forced_config_dir = ""
_defaults: dict = {}
_files: dict = {}
_overrides: dict = {}


# --------------------------------------------------------------- key helpers


def env_name(key: str) -> str:
    """UPPER(key) with "." replaced by "_", no prefix."""
    return key.replace(".", "_").upper()


def expand_home(path: str) -> str:
    if path == "~" or path.startswith("~/"):
        return os.path.join(os.path.expanduser("~"), path[2:])
    return path


def _lower_keys(v):
    if isinstance(v, dict):
        return {str(k).lower(): _lower_keys(x) for k, x in v.items()}
    return v


def _deep_merge(dst: dict, src: dict) -> dict:
    for k, v in src.items():
        if isinstance(v, dict) and isinstance(dst.get(k), dict):
            _deep_merge(dst[k], v)
        else:
            dst[k] = copy.deepcopy(v)
    return dst


_MISSING = object()


def _lookup(m: dict, key: str):
    cur = m
    for part in key.lower().split("."):
        if not isinstance(cur, dict) or part not in cur:
            return _MISSING
        cur = cur[part]
    return cur


def _assign(m: dict, key: str, value) -> None:
    parts = key.lower().split(".")
    cur = m
    for part in parts[:-1]:
        nxt = cur.get(part)
        if not isinstance(nxt, dict):
            nxt = cur[part] = {}
        cur = nxt
    cur[parts[-1]] = value


# ------------------------------------------------------------ directories


def _config_base_dir() -> str:
    base = os.environ.get("XDG_CONFIG_HOME", "").strip()
    return base or os.path.join(os.path.expanduser("~"), ".config")


def get_app_name() -> str:
    return _app_name


def set_app_name(name: str) -> None:
    global _app_name
    _app_name = name


def get_config_dir() -> str:
    """The directory forced by set_config_dir / config_dir=, "" when derived."""
    return _forced_config_dir


def set_config_dir(path: str | None) -> None:
    """Force the app config dir; empty clears the override."""
    global _forced_config_dir
    path = (path or "").strip()
    _forced_config_dir = expand_home(path) if path else ""


def get_app_config_dir() -> str:
    """<XDG_CONFIG_HOME or ~/.config>/<app_name>, or the forced dir; "" if neither."""
    if _forced_config_dir:
        return _forced_config_dir
    if not _app_name:
        return ""
    return os.path.join(_config_base_dir(), _app_name)


def get_app_logs_dir() -> str:
    return os.path.join(get_app_config_dir(), "logs")


def get_app_data_dir() -> str:
    return os.path.join(get_app_config_dir(), "data")


def get_app_secrets_dir() -> str:
    """Credentials that are not config sources (keys, OAuth tokens, cookies)."""
    return os.path.join(get_app_config_dir(), "secrets")


def get_app_assets_dir() -> str:
    """Images and other static media."""
    return os.path.join(get_app_config_dir(), "assets")


def get_app_run_dir() -> str:
    """Runtime files (lock, socket, pid), meaningless once the process exits."""
    return os.path.join(get_app_config_dir(), "run")


def get_app_tmp_dir() -> str:
    """Scratch space; may be deleted at any time."""
    return os.path.join(get_app_config_dir(), "tmp")


def get_app_backup_dir() -> str:
    """<file>.<YYYYMMDD-HHMMSS> backups, never kept in the config root."""
    return os.path.join(get_app_config_dir(), "backup")


def search_paths() -> list[str]:
    paths = [".", "conf"]
    if d := get_app_config_dir():
        paths.append(d)
    return paths


def _find(dirs: list[str], names: list[str]) -> str:
    for d in dirs:
        for n in names:
            p = os.path.join(d, n)
            if os.path.isfile(p):
                return os.path.abspath(p)
    return ""


def sources() -> list[Source]:
    """Every config file the loader reads, lowest precedence first."""
    dirs = search_paths()
    out = []
    for layer, name in _SOURCE_CATALOG:
        names = [name] + ([_ALTERNATES[name]] if name in _ALTERNATES else [])
        out.append(Source(layer, name, _find(dirs, names)))
    return out


# ------------------------------------------------------------------ loading


def _read(path: str) -> str:
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def _load_vault(path: str) -> dict:
    password = os.environ.get(VAULT_PASSWORD_ENV, "")
    token = os.environ.get(VAULT_TOKEN_ENV, "")
    if not password and not token:
        log.debug("vault layer skipped: no credential")
        return {}
    data = _read(path)
    if token:
        return vault.open_with_token(data, vault.load_device_key(), token)
    return vault.open_vault(data, password)


_PARSERS = {
    "yaml": lambda p: formats.parse_yaml(_read(p)),
    "json": lambda p: formats.parse_json(_read(p)),
    "env": lambda p: formats.parse_env(_read(p)),
    "vault": _load_vault,
}


@dataclass(frozen=True)
class Layer:
    layer: str
    name: str
    path: str
    data: dict


def file_layers() -> list[Layer]:
    """Every config file found and parsed, lowest precedence first."""
    out: list[Layer] = []
    for src in sources():
        if not src.path:
            continue
        try:
            data = _PARSERS[src.layer](src.path)
        except Exception as e:  # one bad file must not stop the others
            log.warning(
                "failed to read config file: file=%s path=%s layer=%s err=%s",
                src.name, src.path, src.layer, e,
            )
            continue
        out.append(Layer(src.layer, src.name, src.path, _lower_keys(data or {})))
    return out


def file_settings() -> dict:
    """Merge every config file found in the search path by precedence."""
    merged: dict = {}
    for layer in file_layers():
        _deep_merge(merged, layer.data)
    return merged


def reload() -> None:
    """Re-read every config file (used by the watcher)."""
    global _files
    files = file_settings()
    with _lock:
        _files = files


def default(
    app_name: str | None = None,
    config_dir: str | None = None,
    default_value: str | dict | None = None,
    watch: bool = False,
) -> None:
    """Load configuration. Call once at process start.

    app_name     adds <XDG_CONFIG_HOME or ~/.config>/<app_name> to the search path.
    config_dir   forces that directory instead (``~`` expanded); omitted clears it.
    default_value JSON string or dict: the lowest layer, re-applied every call.
    watch        reload on file change and fire registered callbacks.
    """
    global _defaults, _overrides
    if app_name:
        set_app_name(app_name)
    set_config_dir(config_dir)

    defaults: dict = {}
    if default_value:
        try:
            raw = json.loads(default_value) if isinstance(default_value, str) else default_value
            defaults = _lower_keys(raw)
        except ValueError as e:
            log.warning("invalid default config: app=%s err=%s dir=%s", _app_name, e, get_app_config_dir())
    with _lock:
        _defaults = defaults
        _overrides = {}
    reload()
    log.debug("config loaded: dir=%s", get_app_config_dir())

    if watch:
        from .watcher import start_watch

        start_watch()


def default_values() -> dict | None:
    with _lock:
        return copy.deepcopy(_defaults) if _defaults else None


# ------------------------------------------------------------------ reading


def get(key: str, fallback=None):
    """Value for key: set() > files > OS env > default_value > fallback."""
    with _lock:
        for layer in (_overrides, _files):
            v = _lookup(layer, key)
            if v is not _MISSING:
                return copy.deepcopy(v)
        env = os.environ.get(env_name(key))
        if env is not None:
            return env
        v = _lookup(_defaults, key)
        return fallback if v is _MISSING else copy.deepcopy(v)


def is_set(key: str) -> bool:
    return get(key, _MISSING) is not _MISSING


def get_string(key: str, fallback: str = "") -> str:
    v = get(key)
    if v is None:
        return fallback
    return v if isinstance(v, str) else json.dumps(v) if isinstance(v, (dict, list)) else str(v)


def get_int(key: str, fallback: int = 0) -> int:
    try:
        return int(get(key, fallback))
    except (TypeError, ValueError):
        return fallback


def get_float(key: str, fallback: float = 0.0) -> float:
    try:
        return float(get(key, fallback))
    except (TypeError, ValueError):
        return fallback


def get_bool(key: str, fallback: bool = False) -> bool:
    v = get(key)
    if v is None:
        return fallback
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in ("1", "t", "true", "yes", "y", "on")


def set(key: str, value) -> None:  # noqa: A001 - mirrors viper.Set
    """Highest layer, in memory only."""
    with _lock:
        _assign(_overrides, key, value)


def all_settings() -> dict:
    """Merged view. OS env fills only keys some layer already defines."""
    with _lock:
        merged = copy.deepcopy(_defaults)
        _deep_merge(merged, _files)
        _apply_env(merged, "")
        _deep_merge(merged, _files)
        _deep_merge(merged, _overrides)
        return merged


def _apply_env(m: dict, prefix: str) -> None:
    for k, v in m.items():
        full = f"{prefix}{k}"
        if isinstance(v, dict):
            _apply_env(v, full + ".")
        elif (env := os.environ.get(env_name(full))) is not None:
            m[k] = env


# ------------------------------------------------------------------ profile


def is_production() -> bool:
    """True only when PROFILE is "production" or "prod" (case-insensitive)."""
    profile = get_string(PROFILE_KEY) or os.environ.get(PROFILE_KEY, "")
    return profile.strip().lower() in (PROFILE_PRODUCTION, PROFILE_PRODUCTION_SHORT)


def _reset_for_tests() -> None:
    global _app_name, _forced_config_dir, _defaults, _files, _overrides
    with _lock:
        _app_name, _forced_config_dir = "", ""
        _defaults, _files, _overrides = {}, {}, {}
