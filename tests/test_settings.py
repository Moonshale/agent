"""设置接口测试：默认值、更新与校验。"""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_get_settings_returns_defaults(client: TestClient) -> None:
    response = client.get("/api/v1/settings")

    assert response.status_code == 200
    body = response.json()
    assert body["memory_mode"] == "window"
    assert body["memory_window_messages"] > 0
    assert body["memory_max_tokens"] > 0


def test_update_settings_persists(client: TestClient) -> None:
    response = client.put(
        "/api/v1/settings",
        json={
            "memory_mode": "summary_buffer",
            "memory_window_messages": 6,
            "memory_max_tokens": 1500,
        },
    )

    assert response.status_code == 200
    assert response.json()["memory_mode"] == "summary_buffer"

    body = client.get("/api/v1/settings").json()
    assert body == {
        "memory_mode": "summary_buffer",
        "memory_window_messages": 6,
        "memory_max_tokens": 1500,
    }


def test_update_settings_rejects_unknown_mode(client: TestClient) -> None:
    response = client.put(
        "/api/v1/settings",
        json={"memory_mode": "unknown", "memory_window_messages": 6, "memory_max_tokens": 1500},
    )

    assert response.status_code == 422
