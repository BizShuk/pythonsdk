"""SRE metrics from inf-grafana metric-naming.md, sent over OTLP to VictoriaMetrics.

Names are the final VictoriaMetrics names; ``service`` comes from the resource.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.metrics import Meter, NoOpMeter, Observation
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource

from .settings import Settings

LATENCY_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10)
TASK_STATUSES = ("success", "failure", "timeout", "skipped")
METER_NAME = "pythonsdk.obs"


@dataclass
class _Instruments:
    http_requests: Any
    http_duration: Any
    task_runs: Any
    task_duration: Any
    task_last_success: Any
    task_interval: Any
    start_time: float


_provider: MeterProvider | None = None
_instruments: _Instruments | None = None


def start_metrics(settings: Settings) -> None:
    global _provider, _instruments
    if _provider is not None or not settings.metrics_endpoint:
        return
    interval = settings.export_interval_ms
    reader = PeriodicExportingMetricReader(
        OTLPMetricExporter(endpoint=settings.metrics_endpoint),
        export_interval_millis=interval,
        export_timeout_millis=min(interval, 30000),
    )
    _provider = MeterProvider(
        metric_readers=[reader],
        resource=Resource({"service": settings.service, **settings.attributes}),
    )
    m = _provider.get_meter(METER_NAME)
    start_time = time.time()
    build = {"version": settings.version, "commit": settings.commit}
    m.create_observable_gauge("service_build_info", callbacks=[lambda _: [Observation(1, build)]])
    m.create_observable_gauge("service_start_time_seconds", callbacks=[lambda _: [Observation(start_time)]])
    _instruments = _Instruments(
        http_requests=m.create_counter("http_server_requests_total"),
        http_duration=m.create_histogram(
            "http_server_request_duration_seconds", explicit_bucket_boundaries_advisory=LATENCY_BUCKETS
        ),
        task_runs=m.create_counter("task_runs_total"),
        task_duration=m.create_histogram(
            "task_run_duration_seconds", explicit_bucket_boundaries_advisory=LATENCY_BUCKETS
        ),
        task_last_success=m.create_gauge("task_last_success_timestamp_seconds"),
        task_interval=m.create_gauge("task_interval_seconds"),
        start_time=start_time,
    )


def stop_metrics() -> None:
    global _provider, _instruments
    provider, _provider, _instruments = _provider, None, None
    if provider is not None:
        provider.shutdown()


def meter(name: str = METER_NAME) -> Meter:
    """Meter for business metrics; a no-op meter until start() enables metrics."""
    return _provider.get_meter(name) if _provider is not None else NoOpMeter(name)


def record_http(method: str, route: str, status_code: int, duration_seconds: float) -> None:
    """Records one handled HTTP request.

    ``route`` is the template path, never the raw URL; use ``"unmatched"`` for requests
    no route handled.
    """
    if _instruments is None:
        return
    m = method.upper()
    _instruments.http_requests.add(1, {"method": m, "route": route, "status_code": int(status_code)})
    _instruments.http_duration.record(duration_seconds, {"method": m, "route": route})


def register_task(task: str, interval_seconds: float | None = None) -> None:
    """Declares a task in a long-running process.

    Sends last success = process start time, so a fresh deploy does not alert as a missed run.
    """
    if _instruments is None:
        return
    _instruments.task_last_success.set(_instruments.start_time, {"task": task})
    if interval_seconds and interval_seconds > 0:
        _instruments.task_interval.set(interval_seconds, {"task": task})


def record_task(task: str, status: str, duration_seconds: float) -> None:
    """Records one finished task run in a long-running process."""
    if status not in TASK_STATUSES:
        raise ValueError(f"record_task: status must be one of {'/'.join(TASK_STATUSES)}, got {status!r}")
    if _instruments is None:
        return
    _instruments.task_runs.add(1, {"task": task, "status": status})
    _instruments.task_duration.record(duration_seconds, {"task": task})
    if status == "success":
        _instruments.task_last_success.set(time.time(), {"task": task})
