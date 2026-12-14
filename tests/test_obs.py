import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from opentelemetry.proto.collector.metrics.v1.metrics_service_pb2 import ExportMetricsServiceRequest
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest

from pythonsdk import obs


@pytest.fixture
def collector():
    received: dict[str, list[bytes]] = {"metrics": [], "traces": [], "logs": []}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            received[self.path.split("/")[1]].append(body)
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}", received
    server.shutdown()


def test_settings_default_to_workspace_backends():
    s = obs.resolve_settings({})
    assert s.metrics_endpoint == "https://victoriametrics.local:8428/opentelemetry/v1/metrics"
    assert s.traces_endpoint == "https://tempo.local:4318/v1/traces"
    assert s.logs_endpoint == "https://loki.local:3100/loki/api/v1/push"
    assert s.export_interval_ms == 15000
    assert (s.service, s.version, s.commit) == ("unknown", "dev", "unknown")


def test_settings_service_empty_endpoint_and_sdk_switch():
    s = obs.resolve_settings({
        "OTEL_RESOURCE_ATTRIBUTES": "service=stts,process=worker",
        "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT": "",
        "OTEL_METRIC_EXPORT_INTERVAL": "5000",
    })
    assert s.service == "stts"
    assert s.attributes == {"service": "stts", "process": "worker"}
    assert s.traces_endpoint == ""
    assert s.export_interval_ms == 5000
    off = obs.resolve_settings({"OTEL_SDK_DISABLED": "true"})
    assert (off.metrics_endpoint, off.traces_endpoint, off.logs_endpoint) == ("", "", "")


def test_calls_before_start_are_noops():
    obs.record_http("GET", "/", 200, 0.01)
    with obs.span("noop"):
        assert obs.current_trace_id() == ""
    obs.meter().create_counter("x_total").add(1)


def test_record_task_rejects_unknown_status():
    with pytest.raises(ValueError, match="status must be one of"):
        obs.record_task("fetch", "ok", 1)


def test_start_sends_metrics_traces_and_logs(collector):
    base, received = collector
    obs.start({
        "OTEL_RESOURCE_ATTRIBUTES": "service=demo",
        "OTEL_EXPORTER_OTLP_METRICS_ENDPOINT": f"{base}/metrics",
        "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT": f"{base}/traces",
        "LOKI_PUSH_URL": f"{base}/logs",
        "BUILD_VERSION": "v1.2.3",
        "BUILD_COMMIT": "abc123",
    })
    obs.record_http("get", "/users/{id}", 200, 0.012)
    obs.register_task("fetch", 300)
    obs.record_task("fetch", "success", 1.5)
    obs.meter().create_counter("orders_created_total").add(2)
    with obs.span("user.load", user_id=7):
        trace_id = obs.current_trace_id()
        logging.getLogger("app").info("user loaded", extra={"user_id": 7})
    with pytest.raises(RuntimeError), obs.span("user.fail"):
        raise RuntimeError("boom")
    logging.getLogger("app").debug("dropped below INFO")
    obs.shutdown()

    assert len(trace_id) == 32

    names, resource, labels = set(), {}, set()
    for body in received["metrics"]:
        req = ExportMetricsServiceRequest.FromString(body)
        for rm in req.resource_metrics:
            resource.update({a.key: a.value.string_value for a in rm.resource.attributes})
            for sm in rm.scope_metrics:
                for m in sm.metrics:
                    names.add(m.name)
                    for kind in ("gauge", "sum", "histogram"):
                        if m.HasField(kind):
                            for dp in getattr(m, kind).data_points:
                                labels.update(a.value.string_value for a in dp.attributes)
                    if m.name == "http_server_request_duration_seconds":
                        assert list(m.histogram.data_points[0].explicit_bounds) == list(obs.LATENCY_BUCKETS)
    assert {
        "service_build_info", "service_start_time_seconds", "http_server_requests_total",
        "http_server_request_duration_seconds", "task_runs_total", "task_run_duration_seconds",
        "task_last_success_timestamp_seconds", "task_interval_seconds", "orders_created_total",
    } <= names
    assert resource == {"service": "demo"}
    assert {"v1.2.3", "abc123", "/users/{id}", "GET"} <= labels

    spans = {}
    for body in received["traces"]:
        for rs in ExportTraceServiceRequest.FromString(body).resource_spans:
            assert {a.key: a.value.string_value for a in rs.resource.attributes}["service.name"] == "demo"
            for ss in rs.scope_spans:
                spans.update({s.name: s for s in ss.spans})
    assert spans["user.load"].trace_id.hex() == trace_id
    assert spans["user.fail"].status.code == 2  # STATUS_CODE_ERROR

    push = json.loads(received["logs"][0])
    assert push["streams"][0]["stream"] == {"service": "demo"}
    lines = [json.loads(line) for _, line in push["streams"][0]["values"]]
    assert [l["msg"] for l in lines] == ["user loaded"]
    assert lines[0]["trace_id"] == trace_id
    assert lines[0]["user_id"] == 7
    assert lines[0]["level"] == "INFO"
