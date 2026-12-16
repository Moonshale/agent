"""设置接口测试：默认值、更新与校验。"""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_get_settings_returns_defaults(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    response = client.get("/api/v1/settings", headers=auth_headers)

    assert response.status_code == 200
    body = response.json()
    assert body["memory_mode"] == "window"
    assert body["memory_window_messages"] > 0
    assert body["memory_max_tokens"] > 0
    assert body["long_term_memory_enabled"] is False
    assert body["memory_recall_top_k"] > 0
    assert 0 <= body["memory_min_score"] <= 1


def test_update_settings_persists(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    response = client.put(
        "/api/v1/settings",
        json={
            "memory_mode": "summary_buffer",
            "memory_window_messages": 6,
            "memory_max_tokens": 1500,
        },
        headers=auth_headers,
    )

    assert response.status_code == 200
    assert response.json()["memory_mode"] == "summary_buffer"

    body = client.get("/api/v1/settings", headers=auth_headers).json()
    assert body == {
        "memory_mode": "summary_buffer",
        "memory_window_messages": 6,
        "memory_max_tokens": 1500,
        "long_term_memory_enabled": True,
        "memory_recall_top_k": 5,
        "memory_min_score": 0.3,
    }


def test_settings_are_isolated_between_users(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    client.put(
        "/api/v1/settings",
        json={"memory_mode": "summary", "memory_window_messages": 6, "memory_max_tokens": 1500},
        headers=auth_headers,
    )
    other = client.post(
        "/api/v1/auth/register",
        json={"username": "smith", "password": "secret123"},
    ).json()
    other_headers = {"Authorization": f"Bearer {other['access_token']}"}

    body = client.get("/api/v1/settings", headers=other_headers).json()
    assert body["memory_mode"] == "window"


def test_update_settings_rejects_unknown_mode(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    response = client.put(
        "/api/v1/settings",
        json={"memory_mode": "unknown", "memory_window_messages": 6, "memory_max_tokens": 1500},
        headers=auth_headers,
    )

    assert response.status_code == 422
