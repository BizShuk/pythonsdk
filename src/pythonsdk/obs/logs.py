"""Structured logs to Loki: a stdlib ``logging.Handler`` that batches JSON lines.

Stream label is ``service`` only; level, msg, trace_id and ``extra=`` fields stay in
the JSON body (inf-grafana loki.md contract).
"""

from __future__ import annotations

import json
import logging
import sys
import threading
import time
import urllib.request
from collections import deque
from datetime import datetime, timezone

from .settings import Settings
from .tracing import current_trace_id

FLUSH_INTERVAL_SECONDS = 1.0
MAX_BATCH = 100
MAX_BUFFER = 10000
PUSH_TIMEOUT_SECONDS = 10

# Attributes every LogRecord has; anything else came from ``extra=``.
_RESERVED = set(vars(logging.LogRecord("", 0, "", 0, "", None, None))) | {"message", "asctime", "taskName"}
_LEVEL_NAMES = {"WARNING": "WARN", "CRITICAL": "ERROR"}
_LOG_LEVELS = {"DEBUG": logging.DEBUG, "INFO": logging.INFO, "WARN": logging.WARNING,
               "WARNING": logging.WARNING, "ERROR": logging.ERROR}


def to_json(record: logging.LogRecord) -> str:
    """Formats a record as the workspace JSON log line."""
    body = {
        "time": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds"),
        "level": _LEVEL_NAMES.get(record.levelname, record.levelname),
        "msg": record.getMessage(),
        "logger": record.name,
    }
    body.update({k: v for k, v in vars(record).items() if k not in _RESERVED})
    if record.exc_info:
        body["error"] = logging.Formatter().formatException(record.exc_info)
    trace_id = current_trace_id()
    if trace_id:
        body["trace_id"] = trace_id
    return json.dumps(body, default=str, ensure_ascii=False)


class LokiHandler(logging.Handler):
    def __init__(self, url: str, service: str, level: int = logging.NOTSET) -> None:
        super().__init__(level)
        self.url = url
        self.service = service
        self._buffer: deque[list[str]] = deque(maxlen=MAX_BUFFER)
        self._lock = threading.Lock()
        self._failing = False
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread = threading.Thread(target=self._run, name="loki-push", daemon=True)
        self._thread.start()

    def emit(self, record: logging.LogRecord) -> None:
        try:
            line = to_json(record)
        except Exception:  # noqa: BLE001 - logging must never raise into the caller
            self.handleError(record)
            return
        self._buffer.append([str(time.time_ns()), line])
        if len(self._buffer) >= MAX_BATCH:
            self._wake.set()

    def _run(self) -> None:
        while not self._stop.is_set():
            self._wake.wait(FLUSH_INTERVAL_SECONDS)
            self._wake.clear()
            self.flush()

    def flush(self) -> None:
        with self._lock:
            values = []
            while self._buffer:
                values.append(self._buffer.popleft())
            if not values:
                return
            body = json.dumps({"streams": [{"stream": {"service": self.service}, "values": values}]}).encode()
            req = urllib.request.Request(self.url, data=body, headers={"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=PUSH_TIMEOUT_SECONDS):
                    pass
                self._failing = False
            except Exception as err:  # noqa: BLE001 - a log sink outage must not break the service
                if not self._failing:
                    self._failing = True
                    warn = {"level": "WARN", "msg": "loki push failed", "url": self.url,
                            "service": self.service, "dropped": len(values), "error": repr(err)}
                    sys.stderr.write(json.dumps(warn) + "\n")

    def close(self) -> None:
        self._stop.set()
        self._wake.set()
        self._thread.join(timeout=PUSH_TIMEOUT_SECONDS + 1)
        self.flush()
        super().close()


_handler: LokiHandler | None = None


def start_logs(settings: Settings) -> None:
    """Sets the root logger level from LOG_LEVEL and attaches the Loki handler."""
    global _handler
    root = logging.getLogger()
    root.setLevel(_LOG_LEVELS.get(settings.log_level, logging.INFO))
    if _handler is not None or not settings.logs_endpoint:
        return
    _handler = LokiHandler(settings.logs_endpoint, settings.service)
    root.addHandler(_handler)


def stop_logs() -> None:
    global _handler
    handler, _handler = _handler, None
    if handler is not None:
        logging.getLogger().removeHandler(handler)
        handler.close()
