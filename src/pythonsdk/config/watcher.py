"""Reload config when a known config file changes (mtime polling, no deps)."""

from __future__ import annotations

import logging
import os
import threading
from typing import Callable

from . import config

log = logging.getLogger(__name__)

POLL_INTERVAL = 0.5

ReloadCallback = Callable[[Exception | None], None]

_callbacks: dict[str, ReloadCallback] = {}
_cb_lock = threading.Lock()
_stop: threading.Event | None = None
_thread: threading.Thread | None = None


class WatcherAlreadyRunning(RuntimeError):
    pass


class WatcherNotRunning(RuntimeError):
    pass


def register_reload_callback(name: str, cb: ReloadCallback) -> None:
    with _cb_lock:
        _callbacks[name] = cb


def unregister_reload_callback(name: str) -> None:
    with _cb_lock:
        _callbacks.pop(name, None)


def _snapshot() -> dict[str, float]:
    snap = {}
    for d in config.search_paths():
        for name in config.KNOWN_CONFIG_FILES:
            p = os.path.join(d, name)
            try:
                snap[p] = os.stat(p).st_mtime_ns
            except OSError:
                pass
    return snap


def _invoke_all(err: Exception | None) -> None:
    with _cb_lock:
        cbs = list(_callbacks.items())
    for name, cb in cbs:
        try:
            cb(err)
        except Exception as e:  # a bad callback must not kill the watcher
            log.error("config reload callback failed: name=%s err=%s", name, e)


def _loop(stop: threading.Event) -> None:
    last = _snapshot()
    while not stop.wait(POLL_INTERVAL):
        cur = _snapshot()
        if cur == last:
            continue
        last = cur
        log.info("reloading config due to file change")
        err = None
        try:
            config.reload()
        except Exception as e:
            err = e
        _invoke_all(err)


def start_watch() -> None:
    global _stop, _thread
    if _thread is not None:
        raise WatcherAlreadyRunning("config watcher is already running")
    _stop = threading.Event()
    _thread = threading.Thread(target=_loop, args=(_stop,), name="config-watcher", daemon=True)
    _thread.start()


def stop_watch() -> None:
    global _stop, _thread
    if _thread is None:
        raise WatcherNotRunning("config watcher is not running")
    _stop.set()
    _thread.join()
    _stop, _thread = None, None
