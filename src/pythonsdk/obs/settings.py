"""Resolves observability settings from the environment.

Endpoints default to the workspace backends (VictoriaMetrics, Tempo, Loki on liva).
An endpoint env var set to an empty string turns that signal off;
OTEL_SDK_DISABLED=true turns everything off.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from urllib.parse import unquote

DEFAULT_METRICS_ENDPOINT = "https://victoriametrics.local:8428/opentelemetry/v1/metrics"
DEFAULT_TRACES_ENDPOINT = "https://tempo.local:4318/v1/traces"
DEFAULT_LOGS_ENDPOINT = "https://loki.local:3100/loki/api/v1/push"
DEFAULT_EXPORT_INTERVAL_MS = 15000
UNKNOWN_SERVICE = "unknown"


@dataclass(frozen=True)
class Settings:
    disabled: bool
    service: str
    attributes: dict[str, str] = field(default_factory=dict)
    metrics_endpoint: str = ""
    traces_endpoint: str = ""
    logs_endpoint: str = ""
    export_interval_ms: int = DEFAULT_EXPORT_INTERVAL_MS
    version: str = "dev"
    commit: str = "unknown"
    log_level: str = "INFO"


def parse_resource_attributes(raw: str | None) -> dict[str, str]:
    """Parses OTEL_RESOURCE_ATTRIBUTES ("k1=v1,k2=v2", values percent-encoded)."""
    attrs: dict[str, str] = {}
    for pair in (raw or "").split(","):
        key, sep, value = pair.partition("=")
        key, value = key.strip(), value.strip()
        if sep and key and value:
            attrs[key] = unquote(value)
    return attrs


def _endpoint(env: Mapping[str, str], name: str, fallback: str) -> str:
    value = env.get(name)
    return fallback if value is None else value.strip()


def resolve_settings(env: Mapping[str, str] | None = None) -> Settings:
    env = os.environ if env is None else env
    disabled = env.get("OTEL_SDK_DISABLED", "").strip().lower() == "true"
    attributes = parse_resource_attributes(env.get("OTEL_RESOURCE_ATTRIBUTES"))
    try:
        interval = int(env.get("OTEL_METRIC_EXPORT_INTERVAL", ""))
    except ValueError:
        interval = 0

    def endpoint(name: str, fallback: str) -> str:
        return "" if disabled else _endpoint(env, name, fallback)

    return Settings(
        disabled=disabled,
        service=attributes.get("service") or env.get("OTEL_SERVICE_NAME") or UNKNOWN_SERVICE,
        attributes=attributes,
        metrics_endpoint=endpoint("OTEL_EXPORTER_OTLP_METRICS_ENDPOINT", DEFAULT_METRICS_ENDPOINT),
        traces_endpoint=endpoint("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", DEFAULT_TRACES_ENDPOINT),
        logs_endpoint=endpoint("LOKI_PUSH_URL", DEFAULT_LOGS_ENDPOINT),
        export_interval_ms=interval if interval > 0 else DEFAULT_EXPORT_INTERVAL_MS,
        version=env.get("BUILD_VERSION") or "dev",
        commit=env.get("BUILD_COMMIT") or "unknown",
        log_level=(env.get("LOG_LEVEL") or "INFO").strip().upper(),
    )
