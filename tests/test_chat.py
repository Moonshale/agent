"""对话、会话、上传与登录接口测试（不触达真实模型和向量库）。"""

from __future__ import annotations

import logging

from fastapi.testclient import TestClient

HIT = {
    "rank": 1,
    "title": "民法典",
    "category": "law",
    "chunk": "c1",
    "score": 0.9,
    "text": "向人民法院请求保护民事权利的诉讼时效期间为三年。",
}


def test_health(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_auth_requires_login(client: TestClient) -> None:
    assert client.get("/api/v1/conversations").status_code == 401
    assert client.get("/api/v1/settings").status_code == 401
    assert client.get("/api/v1/memories").status_code == 401
    assert client.get("/api/v1/auth/me").status_code == 401


def test_register_login_and_me(client: TestClient) -> None:
    registered = client.post(
        "/api/v1/auth/register",
        json={"username": "alice", "password": "secret123"},
    )
    assert registered.status_code == 201
    body = registered.json()
    assert body["user"]["username"] == "alice"
    assert "password" not in str(body["user"])

    # 重名注册被拒绝
    duplicate = client.post(
        "/api/v1/auth/register",
        json={"username": "alice", "password": "secret123"},
    )
    assert duplicate.status_code == 409

    # 错误密码与不存在用户返回同一提示
    wrong = client.post(
        "/api/v1/auth/login", json={"username": "alice", "password": "wrong-pass"}
    )
    assert wrong.status_code == 401
    missing = client.post(
        "/api/v1/auth/login", json={"username": "nobody", "password": "secret123"}
    )
    assert missing.status_code == 401

    logged_in = client.post(
        "/api/v1/auth/login", json={"username": "alice", "password": "secret123"}
    )
    assert logged_in.status_code == 200
    token = logged_in.json()["access_token"]

    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["username"] == "alice"

    # 乱写的 token 被拒绝
    bad = client.get("/api/v1/auth/me", headers={"Authorization": "Bearer not-a-jwt"})
    assert bad.status_code == 401


def test_conversation_crud(client: TestClient, auth_headers: dict[str, str]) -> None:
    created = client.post(
        "/api/v1/conversations", json={"title": "测试会话"}, headers=auth_headers
    )
    assert created.status_code == 201
    conversation_id = created.json()["id"]

    listing = client.get("/api/v1/conversations", headers=auth_headers)
    assert listing.status_code == 200
    assert any(item["id"] == conversation_id for item in listing.json())

    detail = client.get(f"/api/v1/conversations/{conversation_id}", headers=auth_headers)
    assert detail.status_code == 200
    assert detail.json()["messages"] == []

    deleted = client.delete(
        f"/api/v1/conversations/{conversation_id}", headers=auth_headers
    )
    assert deleted.status_code == 204
    assert (
        client.get(f"/api/v1/conversations/{conversation_id}", headers=auth_headers).status_code
        == 404
    )


def test_conversations_are_isolated_between_users(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    created = client.post(
        "/api/v1/conversations", json={"title": "我的会话"}, headers=auth_headers
    )
    conversation_id = created.json()["id"]

    other = client.post(
        "/api/v1/auth/register",
        json={"username": "bob", "password": "secret123"},
    ).json()
    other_headers = {"Authorization": f"Bearer {other['access_token']}"}

    # 别人的列表看不到，直接按 id 访问也按不存在处理
    assert client.get("/api/v1/conversations", headers=other_headers).json() == []
    assert (
        client.get(
            f"/api/v1/conversations/{conversation_id}", headers=other_headers
        ).status_code
        == 404
    )
    assert (
        client.delete(
            f"/api/v1/conversations/{conversation_id}", headers=other_headers
        ).status_code
        == 404
    )
    # 拿别人的会话 id 提问同样被拒绝
    assert (
        client.post(
            "/api/v1/chat",
            json={"message": "你好", "conversation_id": conversation_id},
            headers=other_headers,
        ).status_code
        == 404
    )


def test_chat_persists_messages(
    client: TestClient, auth_headers: dict[str, str], monkeypatch
) -> None:
    from app.api.v1 import chat as chat_api

    monkeypatch.setattr(chat_api, "answer_question", lambda *_, **__: ("三年。", [HIT]))

    response = client.post(
        "/api/v1/chat",
        json={"message": "诉讼时效是多久？"},
        headers=auth_headers,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["answer"] == "三年。"
    assert body["sources"][0]["title"] == "民法典"

    detail = client.get(
        f"/api/v1/conversations/{body['conversation_id']}", headers=auth_headers
    )
    roles = [message["role"] for message in detail.json()["messages"]]
    assert roles == ["user", "assistant"]


def test_upload_txt(client: TestClient, auth_headers: dict[str, str]) -> None:
    response = client.post(
        "/api/v1/files/upload",
        files={"file": ("note.txt", "你好，知识库", "text/plain")},
        headers=auth_headers,
    )
    assert response.status_code == 200
    assert response.json()["text_preview"].startswith("你好")


def test_interrupt_does_not_record_trace_or_log(monkeypatch, caplog) -> None:
    """人工确认只是暂停：不落 trace 记录，也不在 INFO 级别多记一条日志。"""
    from app.services import chat_stream

    recorded: list[dict] = []
    monkeypatch.setattr(chat_stream, "_record_turn_trace", lambda *a, **k: recorded.append(k))

    def fake_stream_answer(*args, **kwargs):
        kwargs["on_interrupt"](
            {"action": "tool_confirm", "calls": [{"name": "web_search", "args": {}}]}
        )
        return iter(())

    monkeypatch.setattr(chat_stream, "stream_answer", fake_stream_answer)

    with caplog.at_level(logging.INFO):
        events = list(
            chat_stream.iter_events(
                conversation_id=1,
                title="测试",
                message="最新消息是什么？",
                history=[],
                top_k=None,
                category=None,
                user_id="u1",
            )
        )

    assert [name for name, _ in events] == ["start", "interrupt"]
    assert recorded == []
    assert "chat turn interrupted" not in caplog.text


def test_iter_events_records_request_io(monkeypatch) -> None:
    """请求节点（chat.turn 与 HTTP 根 span）要记录入参和最终输出。"""
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
        InMemorySpanExporter,
    )

    from app.core.telemetry import SPAN_INPUT_ATTR, SPAN_OUTPUT_ATTR
    from app.services import chat_stream

    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    tracer = provider.get_tracer("chat-stream-io-test")
    monkeypatch.setattr(chat_stream, "tracer", tracer)
    monkeypatch.setattr(chat_stream, "_record_turn_trace", lambda *a, **k: None)
    monkeypatch.setattr(chat_stream, "_save_assistant", lambda *a, **k: None)
    monkeypatch.setattr(chat_stream, "schedule_extraction", lambda *a, **k: None)
    monkeypatch.setattr(
        chat_stream,
        "stream_answer",
        lambda *a, **k: iter([("收到", [])]),
    )

    request_span = tracer.start_span("POST /api/v1/chat/stream")
    events = list(
        chat_stream.iter_events(
            conversation_id=7,
            title="测试",
            message="只回复两个字：收到",
            history=[],
            top_k=3,
            category="law",
            user_id="u1",
            request_span=request_span,
        )
    )
    request_span.end()
    spans = {span.name: span for span in exporter.get_finished_spans()}
    provider.shutdown()

    assert [name for name, _ in events][-1] == "done"
    turn_attrs = dict(spans["chat.turn"].attributes or {})
    request_attrs = dict(spans["POST /api/v1/chat/stream"].attributes or {})
    for attrs in (turn_attrs, request_attrs):
        assert "只回复两个字：收到" in attrs[SPAN_INPUT_ATTR]
        assert "conversation_id=7" in attrs[SPAN_INPUT_ATTR]
        assert "top_k=3" in attrs[SPAN_INPUT_ATTR]
        assert "category=law" in attrs[SPAN_INPUT_ATTR]
        assert attrs[SPAN_OUTPUT_ATTR] == "收到"


def test_resume_records_single_final_trace(monkeypatch) -> None:
    """确认后 resume 只落最后一条 done 记录，并沿用首轮的起始时间与分类。"""
    from app.services import chat_stream

    recorded: list[dict] = []
    monkeypatch.setattr(chat_stream, "_record_turn_trace", lambda span, **k: recorded.append(k))
    monkeypatch.setattr(
        chat_stream,
        "get_turn_trace_context",
        lambda thread_id: {
            "carrier": {"traceparent": "00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01"},
            "started_ns": 1700000000000000000,
            "category": "law",
        },
    )
    monkeypatch.setattr(chat_stream, "_save_assistant", lambda *a, **k: None)
    monkeypatch.setattr(chat_stream, "schedule_extraction", lambda *a, **k: None)

    def fake_resume_answer(*, thread_id, approved, on_interrupt=None, **kwargs):
        yield "最终答案", []

    monkeypatch.setattr(chat_stream, "resume_answer", fake_resume_answer)

    events = list(chat_stream.iter_resume_events(conversation_id=1, approved=True, user_id="u1"))

    assert [name for name, _ in events] == ["sources", "delta", "done"]
    assert len(recorded) == 1
    assert recorded[0]["outcome"] == "done"
    assert recorded[0]["answer"] == "最终答案"
    assert recorded[0]["turn_started_ns"] == 1700000000000000000
    assert recorded[0]["category"] == "law"
