"""对话、会话与上传接口测试（不触达真实模型和向量库）。"""

from __future__ import annotations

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


def test_conversation_crud(client: TestClient) -> None:
    created = client.post("/api/v1/conversations", json={"title": "测试会话"})
    assert created.status_code == 201
    conversation_id = created.json()["id"]

    listing = client.get("/api/v1/conversations")
    assert listing.status_code == 200
    assert any(item["id"] == conversation_id for item in listing.json())

    detail = client.get(f"/api/v1/conversations/{conversation_id}")
    assert detail.status_code == 200
    assert detail.json()["messages"] == []

    deleted = client.delete(f"/api/v1/conversations/{conversation_id}")
    assert deleted.status_code == 204
    assert client.get(f"/api/v1/conversations/{conversation_id}").status_code == 404


def test_chat_persists_messages(client: TestClient, monkeypatch) -> None:
    from app.api.v1 import chat as chat_api

    monkeypatch.setattr(chat_api, "answer_question", lambda *_, **__: ("三年。", [HIT]))

    response = client.post("/api/v1/chat", json={"message": "诉讼时效是多久？"})
    assert response.status_code == 200
    body = response.json()
    assert body["answer"] == "三年。"
    assert body["sources"][0]["title"] == "民法典"

    detail = client.get(f"/api/v1/conversations/{body['conversation_id']}")
    roles = [message["role"] for message in detail.json()["messages"]]
    assert roles == ["user", "assistant"]


def test_upload_txt(client: TestClient) -> None:
    response = client.post(
        "/api/v1/files/upload",
        files={"file": ("note.txt", "你好，知识库", "text/plain")},
    )
    assert response.status_code == 200
    assert response.json()["text_preview"].startswith("你好")
