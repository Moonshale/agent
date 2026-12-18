"""后台对话任务（run）与事件续传接口测试（不触达真实模型）。"""

from __future__ import annotations

import json
import threading
import time

from fastapi.testclient import TestClient

HIT = {
    "rank": 1,
    "title": "民法典",
    "category": "law",
    "chunk": "c1",
    "score": 0.9,
    "text": "向人民法院请求保护民事权利的诉讼时效期间为三年。",
}


def _parse_sse(text: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for block in text.split("\n\n"):
        event = None
        data_lines: list[str] = []
        for line in block.split("\n"):
            if line.startswith("event:"):
                event = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].strip())
        if event and data_lines:
            events.append((event, json.loads("\n".join(data_lines))))
    return events


def _wait_run(
    client: TestClient,
    run_id: str,
    headers: dict[str, str],
    predicate,
    timeout: float = 5.0,
) -> dict:
    deadline = time.time() + timeout
    body: dict = {}
    while time.time() < deadline:
        response = client.get(f"/api/v1/chat/runs/{run_id}", headers=headers)
        assert response.status_code == 200, response.text
        body = response.json()
        if predicate(body):
            return body
        time.sleep(0.02)
    raise AssertionError(f"等待任务状态超时：{body}")


def _wait_partial(
    client: TestClient, run_id: str, headers: dict[str, str], text: str
) -> dict:
    return _wait_run(
        client,
        run_id,
        headers,
        lambda body: body["partial_answer"] == text,
    )


def _patch_chat_stream(monkeypatch) -> None:
    from app.services import chat_stream

    monkeypatch.setattr(chat_stream, "schedule_extraction", lambda *a, **k: None)
    monkeypatch.setattr(chat_stream, "_save_assistant", lambda *a, **k: None)
    monkeypatch.setattr(chat_stream, "_record_turn_trace", lambda *a, **k: None)


def test_chat_run_creates_and_replays_events(
    client: TestClient, auth_headers: dict[str, str], monkeypatch
) -> None:
    from app.services import chat_stream

    _patch_chat_stream(monkeypatch)
    monkeypatch.setattr(
        chat_stream,
        "stream_answer",
        lambda *a, **k: iter([("三", [HIT]), ("三年。", [HIT])]),
    )

    created = client.post(
        "/api/v1/chat/runs",
        json={"message": "诉讼时效是多久？"},
        headers=auth_headers,
    )
    assert created.status_code == 201, created.text
    run = created.json()
    run_id = run["run_id"]
    conversation_id = run["conversation_id"]

    done = _wait_run(
        client, run_id, auth_headers, lambda body: body["status"] == "done"
    )
    assert done["partial_answer"] == "三年。"
    assert done["sources"][0]["title"] == "民法典"

    stream = client.get(
        f"/api/v1/chat/runs/{run_id}/events?after_seq=0", headers=auth_headers
    )
    assert stream.status_code == 200
    events = _parse_sse(stream.text)
    names = [name for name, _ in events]
    assert names[0] == "start"
    assert names[-1] == "done"
    assert names.count("delta") == 2
    seqs = [data["seq"] for _, data in events]
    assert seqs == list(range(1, len(seqs) + 1))
    assert events[0][1]["conversation_id"] == conversation_id

    # 续传：只返回 after_seq 之后的事件
    tail = client.get(
        f"/api/v1/chat/runs/{run_id}/events?after_seq=2", headers=auth_headers
    )
    tail_events = _parse_sse(tail.text)
    assert [data["seq"] for _, data in tail_events] == seqs[2:]


def test_interrupt_then_resume_keeps_same_run(
    client: TestClient, auth_headers: dict[str, str], monkeypatch
) -> None:
    from app.services import chat_stream

    _patch_chat_stream(monkeypatch)
    monkeypatch.setattr(chat_stream, "get_turn_trace_context", lambda _tid: None)

    def fake_stream_answer(*args, **kwargs):
        kwargs["on_interrupt"](
            {
                "action": "tool_confirm",
                "calls": [{"id": "call-1", "name": "web_search", "args": {"q": "x"}}],
            }
        )
        return iter(())

    monkeypatch.setattr(chat_stream, "stream_answer", fake_stream_answer)

    def fake_resume_answer(*, thread_id, approved, on_interrupt=None, **kwargs):
        yield "最终答案", [HIT]

    monkeypatch.setattr(chat_stream, "resume_answer", fake_resume_answer)

    created = client.post(
        "/api/v1/chat/runs",
        json={"message": "最新消息是什么？"},
        headers=auth_headers,
    )
    assert created.status_code == 201, created.text
    run_id = created.json()["run_id"]
    conversation_id = created.json()["conversation_id"]

    waiting = _wait_run(
        client, run_id, auth_headers, lambda body: body["status"] == "waiting_confirm"
    )
    assert waiting["pending"]["calls"][0]["name"] == "web_search"

    # 会话详情带回挂起中的任务，供切换会话/刷新后恢复确认卡片
    detail = client.get(
        f"/api/v1/conversations/{conversation_id}", headers=auth_headers
    ).json()
    assert detail["active_run"]["run_id"] == run_id
    assert detail["active_run"]["pending"]["action"] == "tool_confirm"

    # waiting_confirm 时订阅事件会先回放 interrupt 再结束本轮流
    waiting_stream = client.get(
        f"/api/v1/chat/runs/{run_id}/events?after_seq=0", headers=auth_headers
    )
    waiting_events = _parse_sse(waiting_stream.text)
    assert [name for name, _ in waiting_events] == ["start", "interrupt"]

    resumed = client.post(
        f"/api/v1/chat/runs/{run_id}/resume",
        json={"approved": True},
        headers=auth_headers,
    )
    assert resumed.status_code == 200, resumed.text
    assert resumed.json()["run_id"] == run_id
    last_seq = resumed.json()["last_seq"]

    done = _wait_run(
        client, run_id, auth_headers, lambda body: body["status"] == "done"
    )
    assert done["partial_answer"] == "最终答案"

    # 同一 run 事件继续递增，续订从返回的 last_seq 之后开始
    tail = client.get(
        f"/api/v1/chat/runs/{run_id}/events?after_seq={last_seq}",
        headers=auth_headers,
    )
    tail_events = _parse_sse(tail.text)
    assert [name for name, _ in tail_events][-1] == "done"
    assert tail_events[0][1]["seq"] == last_seq + 1

    full = client.get(
        f"/api/v1/chat/runs/{run_id}/events?after_seq=0", headers=auth_headers
    )
    names = [name for name, _ in _parse_sse(full.text)]
    assert names == ["start", "interrupt", "sources", "delta", "done"]


def test_active_run_conflict_and_cancel(
    client: TestClient, auth_headers: dict[str, str], monkeypatch
) -> None:
    from app.services import chat_stream

    _patch_chat_stream(monkeypatch)
    gate = threading.Event()
    finished = threading.Event()

    def fake_stream_answer(*args, **kwargs):
        def frames():
            try:
                yield "第一段", [HIT]
                gate.wait(timeout=5)
                yield "第一段第二段", [HIT]
            finally:
                finished.set()

        return frames()

    monkeypatch.setattr(chat_stream, "stream_answer", fake_stream_answer)

    created = client.post(
        "/api/v1/chat/runs", json={"message": "慢一点回答"}, headers=auth_headers
    )
    assert created.status_code == 201, created.text
    run_id = created.json()["run_id"]
    conversation_id = created.json()["conversation_id"]

    _wait_partial(client, run_id, auth_headers, "第一段")

    # 同一会话已有活跃任务时禁止再开一个，且不能重复落用户消息
    conflict = client.post(
        "/api/v1/chat/runs",
        json={"message": "再来一次", "conversation_id": conversation_id},
        headers=auth_headers,
    )
    assert conflict.status_code == 409

    detail = client.get(
        f"/api/v1/conversations/{conversation_id}", headers=auth_headers
    ).json()
    assert detail["active_run"]["status"] == "running"
    assert [m["role"] for m in detail["messages"]] == ["user"]

    cancelled = client.post(
        f"/api/v1/chat/runs/{run_id}/cancel", headers=auth_headers
    )
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "cancelled"

    gate.set()
    assert finished.wait(timeout=5)

    # 取消后 worker 不再发布事件，重复取消幂等
    events = _parse_sse(
        client.get(
            f"/api/v1/chat/runs/{run_id}/events?after_seq=0", headers=auth_headers
        ).text
    )
    assert events[-1][0] == "cancelled"
    assert [name for name, _ in events].count("delta") == 1

    again = client.post(f"/api/v1/chat/runs/{run_id}/cancel", headers=auth_headers)
    assert again.status_code == 200
    assert again.json()["status"] == "cancelled"
    assert again.json()["last_seq"] == cancelled.json()["last_seq"]


def test_closing_subscription_does_not_cancel_run(
    client: TestClient, auth_headers: dict[str, str], monkeypatch
) -> None:
    from app.api.v1.chat_runs import _iter_run_sse
    from app.services import chat_stream

    _patch_chat_stream(monkeypatch)
    gate = threading.Event()

    def fake_stream_answer(*args, **kwargs):
        def frames():
            yield "第一段", [HIT]
            gate.wait(timeout=5)
            yield "第一段第二段", [HIT]

        return frames()

    monkeypatch.setattr(chat_stream, "stream_answer", fake_stream_answer)

    created = client.post(
        "/api/v1/chat/runs", json={"message": "切走再回来"}, headers=auth_headers
    )
    run_id = created.json()["run_id"]
    _wait_partial(client, run_id, auth_headers, "第一段")

    # 只消费部分事件就断开订阅
    subscription = _iter_run_sse(run_id, 0)
    assert next(subscription).startswith("event: start")
    subscription.close()

    # 任务不受断开影响，继续跑完
    gate.set()
    done = _wait_run(
        client, run_id, auth_headers, lambda body: body["status"] == "done"
    )
    assert done["partial_answer"] == "第一段第二段"


def test_status_event_persists_and_clears(
    client: TestClient, auth_headers: dict[str, str], monkeypatch
) -> None:
    """工具执行期间的进度提示要落库供切换会话恢复，并在正文/结束时清空。"""
    from app.services import chat_stream
    from app.services.agent import StatusFrame

    _patch_chat_stream(monkeypatch)
    gate = threading.Event()

    def fake_stream_answer(*args, **kwargs):
        def frames():
            yield StatusFrame("正在查询北京天气、查询上海天气…")
            gate.wait(timeout=5)
            yield "今天晴。", [HIT]

        return frames()

    monkeypatch.setattr(chat_stream, "stream_answer", fake_stream_answer)

    created = client.post(
        "/api/v1/chat/runs", json={"message": "天气怎么样"}, headers=auth_headers
    )
    assert created.status_code == 201, created.text
    run_id = created.json()["run_id"]
    conversation_id = created.json()["conversation_id"]

    pending = _wait_run(
        client,
        run_id,
        auth_headers,
        lambda body: body["status_text"] == "正在查询北京天气、查询上海天气…",
    )
    assert pending["status"] == "running"
    assert pending["partial_answer"] == ""

    detail = client.get(
        f"/api/v1/conversations/{conversation_id}", headers=auth_headers
    ).json()
    assert detail["active_run"]["status_text"] == "正在查询北京天气、查询上海天气…"

    gate.set()
    done = _wait_run(
        client, run_id, auth_headers, lambda body: body["status"] == "done"
    )
    assert done["status_text"] is None
    assert done["partial_answer"] == "今天晴。"

    events = _parse_sse(
        client.get(
            f"/api/v1/chat/runs/{run_id}/events?after_seq=0", headers=auth_headers
        ).text
    )
    assert [name for name, _ in events] == ["start", "status", "sources", "delta", "done"]
    assert events[1][1]["text"] == "正在查询北京天气、查询上海天气…"


def test_run_requires_owner_and_supports_query_token(
    client: TestClient, auth_headers: dict[str, str], monkeypatch
) -> None:
    from app.services import chat_stream

    _patch_chat_stream(monkeypatch)
    monkeypatch.setattr(
        chat_stream, "stream_answer", lambda *a, **k: iter([("好", [HIT])])
    )

    created = client.post(
        "/api/v1/chat/runs", json={"message": "你好"}, headers=auth_headers
    )
    run_id = created.json()["run_id"]
    _wait_run(client, run_id, auth_headers, lambda body: body["status"] == "done")

    other = client.post(
        "/api/v1/auth/register",
        json={"username": "bob", "password": "secret123"},
    ).json()
    other_headers = {"Authorization": f"Bearer {other['access_token']}"}
    assert client.get(f"/api/v1/chat/runs/{run_id}", headers=other_headers).status_code == 404
    assert (
        client.get(
            f"/api/v1/chat/runs/{run_id}/events", headers=other_headers
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/chat/runs/{run_id}/resume",
            json={"approved": True},
            headers=other_headers,
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/chat/runs/{run_id}/cancel", headers=other_headers
        ).status_code
        == 404
    )

    # 未登录拒绝；查询参数 token（EventSource）可用
    assert client.get(f"/api/v1/chat/runs/{run_id}/events").status_code == 401
    token = auth_headers["Authorization"].split(" ", 1)[1]
    with_token = client.get(
        f"/api/v1/chat/runs/{run_id}/events?after_seq=0&token={token}"
    )
    assert with_token.status_code == 200
    assert _parse_sse(with_token.text)[-1][0] == "done"
