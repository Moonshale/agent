"""管理台接口单测：用户列表、trace 列表与调用链详情。"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi.testclient import TestClient
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor

from app.core.config import get_settings
from app.core.telemetry import record_span_error
from app.db.trace_store import (
    TraceStoreExporter,
    init_trace_store,
    record_trace_turn,
    shutdown_trace_store,
)


def test_admin_users_list_and_search(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    response = client.get("/api/v1/admin/users")
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["total"] >= 1
    assert any(item["username"] == "tester" for item in data["items"])

    search = client.get("/api/v1/admin/users", params={"keyword": "tester"})
    assert search.status_code == 200
    result = search.json()
    assert result["total"] == 1
    assert result["items"][0]["username"] == "tester"
    assert "password_hash" not in result["items"][0]

    empty = client.get("/api/v1/admin/users", params={"keyword": "no-such-user"})
    assert empty.status_code == 200
    assert empty.json()["total"] == 0


def test_trace_store_and_admin_detail(client: TestClient, tmp_path) -> None:
    db_path = tmp_path / "traces.db"
    trace_url = f"sqlite+pysqlite:///{db_path.as_posix()}"
    settings = get_settings().model_copy(
        update={"trace_db_enabled": True, "trace_database_url": trace_url}
    )
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(TraceStoreExporter()))
    tracer = provider.get_tracer("admin-test")

    try:
        assert init_trace_store(settings) is True

        with tracer.start_as_current_span("chat.turn") as root:
            ctx = root.get_span_context()
            trace_id = f"{ctx.trace_id:032x}"
            record_trace_turn(
                trace_id=trace_id,
                query="什么是 RAG？",
                answer="检索增强生成。",
                info_type="通用问答",
                request_time=datetime.now(UTC),
                user_id="user-1",
                outcome="done",
                duration_ms=12.5,
            )
            with tracer.start_as_current_span("llm.call") as llm:
                llm.set_attribute("llm.usage.input_tokens", 11)
                llm.set_attribute("llm.usage.output_tokens", 7)
                llm.set_attribute("span.input", "[human]\n什么是 RAG？")
                llm.set_attribute("span.output", "检索增强生成。")
                llm.set_attribute("span.raw_output", '{"content": "检索增强生成。"}')

        listed = client.get("/api/v1/admin/traces")
        assert listed.status_code == 200, listed.text
        payload = listed.json()
        item = next(row for row in payload["items"] if row["trace_id"] == trace_id)
        assert item["query"] == "什么是 RAG？"
        assert item["answer"] == "检索增强生成。"
        assert item["info_type"] == "通用问答"
        # 列表行聚合 span 的 token / 模型 / 工具 / 重试与失败摘要
        assert item["input_tokens"] == 11
        assert item["output_tokens"] == 7
        assert item["total_tokens"] == 18
        assert item["retry_count"] == 0
        assert item["error_summary"] is None

        detail = client.get(f"/api/v1/admin/traces/{trace_id}")
        assert detail.status_code == 200, detail.text
        body = detail.json()
        assert len(body["spans"]) == 2
        names = {span["name"] for span in body["spans"]}
        assert names == {"chat.turn", "llm.call"}
        llm_span = next(span for span in body["spans"] if span["name"] == "llm.call")
        root_span = next(span for span in body["spans"] if span["name"] == "chat.turn")
        assert llm_span["parent_span_id"] == root_span["span_id"]
        assert llm_span["input_tokens"] == 11
        assert llm_span["output_tokens"] == 7
        assert llm_span["total_tokens"] == 18
        assert llm_span["input"] == "[human]\n什么是 RAG？"
        assert llm_span["output"] == "检索增强生成。"
        assert llm_span["raw_output"] == '{"content": "检索增强生成。"}'
        assert "span.input" not in llm_span["attributes"]
        assert "span.output" not in llm_span["attributes"]
        assert "span.raw_output" not in llm_span["attributes"]
        assert root_span["input"] == ""
        assert root_span["output"] == ""
        assert root_span["raw_output"] == ""
        assert body["total_tokens"] == 18
        assert body["input_tokens"] == 11
        assert body["output_tokens"] == 7

        missing = client.get("/api/v1/admin/traces/not-exist")
        assert missing.status_code == 404
        assert missing.json()["code"] == "not_found"
    finally:
        provider.shutdown()
        shutdown_trace_store()


def test_trace_detail_hides_db_and_transport_spans(client: TestClient, tmp_path) -> None:
    from sqlalchemy import create_engine

    from app.db.trace_store import trace_records, trace_spans

    db_path = tmp_path / "traces_hidden.db"
    trace_url = f"sqlite+pysqlite:///{db_path.as_posix()}"
    settings = get_settings().model_copy(
        update={"trace_db_enabled": True, "trace_database_url": trace_url}
    )
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(TraceStoreExporter()))
    tracer = provider.get_tracer("admin-hidden-test")

    try:
        assert init_trace_store(settings) is True

        # 导出阶段直接丢弃数据库操作与 ASGI 收发 span
        with tracer.start_as_current_span("POST /api/v1/chat/stream") as root:
            ctx = root.get_span_context()
            trace_id = f"{ctx.trace_id:032x}"
            record_trace_turn(
                trace_id=trace_id,
                query="你好",
                answer="你好！",
                info_type="通用问答",
                request_time=datetime.now(UTC),
                outcome="done",
            )
            with tracer.start_as_current_span("chat.turn"):
                with tracer.start_as_current_span("SELECT qa_agent") as db_span:
                    db_span.set_attribute("db.system", "postgresql")
                    db_span.set_attribute("db.statement", "SELECT 1")
                with tracer.start_as_current_span("llm.call"):
                    pass
            with tracer.start_as_current_span("POST /api/v1/chat/stream http send") as send:
                send.set_attribute("asgi.event.type", "http.response.body")

        detail = client.get(f"/api/v1/admin/traces/{trace_id}")
        assert detail.status_code == 200, detail.text
        names = {span["name"] for span in detail.json()["spans"]}
        assert names == {"POST /api/v1/chat/stream", "chat.turn", "llm.call"}

        # 兼容历史数据：读取时过滤隐藏 span，并把子节点挂回最近的可见祖先
        now = datetime.now(UTC)
        legacy_trace_id = "a" * 32
        engine = create_engine(trace_url)
        with engine.begin() as conn:
            conn.execute(
                trace_records.insert().values(
                    trace_id=legacy_trace_id,
                    query="历史数据",
                    answer="ok",
                    info_type="通用问答",
                    request_time=now,
                    outcome="done",
                )
            )
            conn.execute(
                trace_spans.insert(),
                [
                    {
                        "trace_id": legacy_trace_id,
                        "span_id": "1" * 16,
                        "parent_span_id": None,
                        "name": "POST /api/v1/chat/stream",
                        "kind": "SERVER",
                        "start_time": now,
                        "end_time": now,
                        "duration_ms": 10.0,
                        "attributes": None,
                        "status_code": "UNSET",
                        "status_message": None,
                    },
                    {
                        "trace_id": legacy_trace_id,
                        "span_id": "2" * 16,
                        "parent_span_id": "1" * 16,
                        "name": "SELECT qa_agent",
                        "kind": "CLIENT",
                        "start_time": now,
                        "end_time": now,
                        "duration_ms": 2.0,
                        "attributes": {"db.system": "postgresql"},
                        "status_code": "UNSET",
                        "status_message": None,
                    },
                    {
                        "trace_id": legacy_trace_id,
                        "span_id": "3" * 16,
                        "parent_span_id": "2" * 16,
                        "name": "memory.recall",
                        "kind": "INTERNAL",
                        "start_time": now,
                        "end_time": now,
                        "duration_ms": 1.0,
                        "attributes": None,
                        "status_code": "UNSET",
                        "status_message": None,
                    },
                    {
                        "trace_id": legacy_trace_id,
                        "span_id": "4" * 16,
                        "parent_span_id": "1" * 16,
                        "name": "GET /api/v1/chat/ws websocket send",
                        "kind": "INTERNAL",
                        "start_time": now,
                        "end_time": now,
                        "duration_ms": 1.0,
                        "attributes": {"asgi.event.type": "websocket.send"},
                        "status_code": "UNSET",
                        "status_message": None,
                    },
                ],
            )
        engine.dispose()

        legacy = client.get(f"/api/v1/admin/traces/{legacy_trace_id}")
        assert legacy.status_code == 200, legacy.text
        spans = legacy.json()["spans"]
        assert {span["name"] for span in spans} == {
            "POST /api/v1/chat/stream",
            "memory.recall",
        }
        recall = next(span for span in spans if span["name"] == "memory.recall")
        assert recall["parent_span_id"] == "1" * 16
    finally:
        provider.shutdown()
        shutdown_trace_store()


def test_trace_aggregates_model_tool_retry_and_error_summary(
    client: TestClient, tmp_path
) -> None:
    db_path = tmp_path / "traces_agg.db"
    trace_url = f"sqlite+pysqlite:///{db_path.as_posix()}"
    settings = get_settings().model_copy(
        update={"trace_db_enabled": True, "trace_database_url": trace_url}
    )
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(TraceStoreExporter()))
    tracer = provider.get_tracer("admin-agg-test")

    try:
        assert init_trace_store(settings) is True
        with tracer.start_as_current_span("chat.turn") as root:
            ctx = root.get_span_context()
            trace_id = f"{ctx.trace_id:032x}"
            record_trace_turn(
                trace_id=trace_id,
                query="北京天气",
                answer="",
                info_type="实时天气",
                request_time=datetime.now(UTC),
                outcome="error",
                duration_ms=88.0,
            )
            with tracer.start_as_current_span("llm.call") as llm:
                llm.set_attribute("llm.model", "deepseek-chat")
                llm.set_attribute("llm.usage.input_tokens", 100)
                llm.set_attribute("llm.usage.output_tokens", 20)
                llm.set_attribute("llm.retry_count", 2)
                llm.set_attribute("llm.retry_reasons", "APIConnectionError,APIConnectionError")
            with tracer.start_as_current_span("tool.call") as tool:
                tool.set_attribute("tool.name", "get_weather")
                tool.set_attribute("tool.is_retry", True)
                tool.set_attribute("tool.attempt", 2)
                tool.set_attribute("tool.retry_reason", "previous_call_failed")
            with tracer.start_as_current_span("llm.call") as failed:
                failed.set_attribute("llm.model", "deepseek-chat")
                record_span_error(failed, RuntimeError("上游限流"))

        expected = {
            "input_tokens": 100,
            "output_tokens": 20,
            "total_tokens": 120,
            "models": ["deepseek-chat"],
            "tools": ["get_weather"],
            "retry_count": 3,
            "error_summary": "RuntimeError: 上游限流",
        }
        detail = client.get(f"/api/v1/admin/traces/{trace_id}")
        assert detail.status_code == 200, detail.text
        body = detail.json()
        for key, value in expected.items():
            assert body[key] == value, key

        listed = client.get("/api/v1/admin/traces")
        assert listed.status_code == 200, listed.text
        item = next(
            row for row in listed.json()["items"] if row["trace_id"] == trace_id
        )
        for key, value in expected.items():
            assert item[key] == value, key
    finally:
        provider.shutdown()
        shutdown_trace_store()
