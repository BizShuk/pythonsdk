"""Observability: metrics -> VictoriaMetrics, traces -> Tempo, logs -> Loki.

    import logging
    from pythonsdk import obs

    obs.start()
    obs.record_http("GET", "/users/{id}", 200, 0.012)
    with obs.span("user.load", user_id=7):
        logging.getLogger(__name__).info("user loaded", extra={"user_id": 7})
    obs.shutdown()
"""

from .logs import LokiHandler, to_json
from .metrics import LATENCY_BUCKETS, TASK_STATUSES, meter, record_http, record_task, register_task
from .obs import shutdown, start
from .settings import (
    DEFAULT_EXPORT_INTERVAL_MS,
    DEFAULT_LOGS_ENDPOINT,
    DEFAULT_METRICS_ENDPOINT,
    DEFAULT_TRACES_ENDPOINT,
    Settings,
    resolve_settings,
)
from .tracing import current_trace_id, span, tracer

__all__ = [n for n in dir() if not n.startswith("_")]
