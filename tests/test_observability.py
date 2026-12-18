"""可观测骨架的轻量单测：request_id 透传、JSON 日志字段与 trace context 传播。"""

from __future__ import annotations

import json
import logging

from fastapi.testclient import TestClient
from opentelemetry import trace
from sqlalchemy import create_engine, text

from app.core.config import get_settings
from app.core.logging import JsonFormatter, request_id_var
from app.core.telemetry import (
    SPAN_ERROR_MESSAGE_ATTR,
    SPAN_ERROR_TYPE_ATTR,
    SPAN_INPUT_ATTR,
    SPAN_IO_MAX_CHARS,
    SPAN_OUTPUT_ATTR,
    SPAN_RAW_OUTPUT_ATTR,
    inject_trace_context,
    record_span_error,
    set_span_io,
    use_trace_context,
)
from app.db.log_store import init_log_store, shutdown_log_store


def test_health_echoes_request_id(client: TestClient) -> None:
    response = client.get("/health", headers={"X-Request-ID": "req-test-123"})
    assert response.status_code == 200
    assert response.headers["x-request-id"] == "req-test-123"


def test_health_generates_request_id(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.headers.get("x-request-id")


def test_json_formatter_includes_trace_and_request_context() -> None:
    token = request_id_var.set("req-log-test")
    try:
        tracer = trace.get_tracer("observability-test")
        with tracer.start_as_current_span("unit") as span:
            span_context = span.get_span_context()
            record = logging.LogRecord("test", logging.INFO, __file__, 1, "hello", (), None)
            record.extra_fields = {"answer_chars": 5}
            payload = json.loads(JsonFormatter().format(record))
    finally:
        request_id_var.reset(token)

    assert payload["message"] == "hello"
    assert payload["request_id"] == "req-log-test"
    assert payload["trace_id"] == f"{span_context.trace_id:032x}"
    assert payload["span_id"] == f"{span_context.span_id:016x}"
    assert payload["answer_chars"] == 5


def test_set_span_io_truncates_long_text() -> None:
    from opentelemetry.sdk.trace import TracerProvider

    provider = TracerProvider()
    tracer = provider.get_tracer("observability-test")
    with tracer.start_as_current_span("unit") as span:
        set_span_io(
            span,
            input_text="a" * (SPAN_IO_MAX_CHARS + 5),
            output_text="ok",
            raw_output_text='{"content": "ok"}',
        )
        attrs = dict(span.attributes or {})
    provider.shutdown()

    assert attrs[SPAN_OUTPUT_ATTR] == "ok"
    assert attrs[SPAN_RAW_OUTPUT_ATTR] == '{"content": "ok"}'
    assert attrs[SPAN_INPUT_ATTR].startswith("a" * SPAN_IO_MAX_CHARS)
    assert f"共 {SPAN_IO_MAX_CHARS + 5} 字" in attrs[SPAN_INPUT_ATTR]
    assert len(attrs[SPAN_INPUT_ATTR]) < SPAN_IO_MAX_CHARS + 30


def test_record_span_error_writes_root_cause_to_status_and_attributes() -> None:
    from opentelemetry.sdk.trace import TracerProvider

    provider = TracerProvider()
    tracer = provider.get_tracer("observability-test")
    with tracer.start_as_current_span("unit") as span:
        record_span_error(span, ValueError("上游返回 500"))
        attrs = dict(span.attributes or {})
        status = span.status
    provider.shutdown()

    assert attrs[SPAN_ERROR_TYPE_ATTR] == "ValueError"
    assert attrs[SPAN_ERROR_MESSAGE_ATTR] == "ValueError: 上游返回 500"
    assert status.status_code.name == "ERROR"
    assert status.description == "ValueError: 上游返回 500"


def test_trace_context_roundtrip_across_threads() -> None:
    tracer = trace.get_tracer("observability-test")
    with tracer.start_as_current_span("parent") as parent:
        carrier = inject_trace_context()
    assert "traceparent" in carrier

    with use_trace_context(carrier), tracer.start_as_current_span("child") as child:
        child_context = child.get_span_context()
        parent_id = child.parent.span_id if child.parent else None

    assert child_context.trace_id == parent.get_span_context().trace_id
    assert parent_id == parent.get_span_context().span_id


def test_logs_persisted_to_separate_database(tmp_path) -> None:
    db_path = tmp_path / "logs.db"
    log_url = f"sqlite+pysqlite:///{db_path.as_posix()}"
    settings = get_settings().model_copy(
        update={"log_db_enabled": True, "log_database_url": log_url}
    )
    token = request_id_var.set("req-db-log")
    try:
        assert init_log_store(settings) is True
        logging.getLogger("observability-test").warning(
            "to db", extra={"extra_fields": {"answer_chars": 7}}
        )
    finally:
        request_id_var.reset(token)
        shutdown_log_store()

    engine = create_engine(log_url)
    try:
        with engine.connect() as conn:
            row = (
                conn.execute(
                    text("SELECT level, logger, message, request_id, extra FROM app_logs")
                )
                .mappings()
                .one()
            )
    finally:
        engine.dispose()

    assert row["level"] == "WARNING"
    assert row["logger"] == "observability-test"
    assert row["message"] == "to db"
    assert row["request_id"] == "req-db-log"
    assert json.loads(row["extra"]) == {"answer_chars": 7}
