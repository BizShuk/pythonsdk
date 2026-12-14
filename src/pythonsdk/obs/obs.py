"""Lifecycle: start() turns on metrics, traces and Loki logs from the environment;
shutdown() flushes and stops them."""

from __future__ import annotations

from collections.abc import Mapping

from .logs import start_logs, stop_logs
from .metrics import start_metrics, stop_metrics
from .settings import Settings, resolve_settings
from .tracing import start_tracing, stop_tracing

_current: Settings | None = None


def start(env: Mapping[str, str] | None = None) -> Settings:
    """Starts every signal whose endpoint resolves to a non-empty value. Safe to call twice."""
    global _current
    if _current is not None:
        return _current
    settings = resolve_settings(env)
    start_metrics(settings)
    start_tracing(settings)
    start_logs(settings)
    _current = settings
    return settings


def shutdown() -> None:
    """Flushes pending metrics, spans and log lines, then stops all signals."""
    global _current
    if _current is None:
        return
    _current = None
    stop_tracing()
    stop_logs()
    stop_metrics()
