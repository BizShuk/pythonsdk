"""Traces over OTLP to Tempo. Span context follows calls via contextvars."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from .settings import Settings

TRACER_NAME = "pythonsdk.obs"

_provider: TracerProvider | None = None


def start_tracing(settings: Settings) -> None:
    global _provider
    if _provider is not None or not settings.traces_endpoint:
        return
    _provider = TracerProvider(
        resource=Resource({"service.name": settings.service, "service": settings.service, **settings.attributes})
    )
    _provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=settings.traces_endpoint)))


def stop_tracing() -> None:
    global _provider
    provider, _provider = _provider, None
    if provider is not None:
        provider.shutdown()


def tracer(name: str = TRACER_NAME) -> trace.Tracer:
    """Tracer for manual spans; a no-op tracer until start() enables tracing."""
    return _provider.get_tracer(name) if _provider is not None else trace.NoOpTracer()


@contextmanager
def span(name: str, **attributes: Any) -> Iterator[trace.Span]:
    """Runs the ``with`` block inside a new active span.

    Exceptions are recorded on the span (status ERROR) and re-raised.
    """
    with tracer().start_as_current_span(name, attributes=attributes or None) as s:
        yield s


def current_trace_id() -> str:
    """Trace id of the active span as 32 hex chars, or '' outside a span."""
    sc = trace.get_current_span().get_span_context()
    return format(sc.trace_id, "032x") if sc.is_valid else ""
