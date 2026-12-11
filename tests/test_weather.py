"""和风天气工具测试：地理编码、v1 字段映射、配置缺失与错误提示。"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import SecretStr

from app.core.exceptions import UpstreamError
from app.tools import weather

GEOCODING = {
    "results": [
        {
            "name": "北京",
            "latitude": 39.9075,
            "longitude": 116.39723,
            "country": "中国",
            "admin1": "北京市",
            "timezone": "Asia/Shanghai",
        }
    ]
}

WEATHER_NOW = {
    "validTime": "2026-12-11T20:10+08:00",
    "condition": {"text": "晴", "code": "100"},
    "temperature": {"value": 8.04, "unit": "°C"},
    "feelsLike": {"value": 5.96, "unit": "°C"},
    "humidity": 0.45,
    "wind": {
        "direction": {"degree": 315, "compass": "nw"},
        "speed": {"value": 4.74, "unit": "m/s"},
        "scale": 3,
    },
    "precipitation": {"amount": {"value": 0, "unit": "mm"}, "type": "none"},
    "pressure": {"value": 1023.4, "unit": "hPa"},
    "visibility": {"value": 20000, "unit": "m"},
}


class FakeResponse:
    def __init__(self, payload: dict[str, Any], status_code: int = 200) -> None:
        self.payload = payload
        self.status_code = status_code
        self.text = str(payload)
        self.reason_phrase = "OK"

    def json(self) -> dict[str, Any]:
        return self.payload


def _settings(host: str = "h2a9cf3mhs.xy.qweatherapi.com", key: str = "key") -> SimpleNamespace:
    return SimpleNamespace(qweather_api_key=SecretStr(key), qweather_api_host=host)


def test_get_weather_maps_fields(monkeypatch) -> None:
    monkeypatch.setattr(weather, "get_settings", lambda: _settings())
    calls: list[dict[str, Any]] = []

    def fake_get(
        url: str, params: dict[str, Any], timeout: int, headers: dict[str, str] | None = None
    ):
        calls.append({"url": url, "params": params, "headers": headers})
        return FakeResponse(GEOCODING if "geocoding" in url else WEATHER_NOW)

    monkeypatch.setattr(weather.httpx, "get", fake_get)

    data = weather.run_get_weather("北京")

    assert calls[0]["url"] == weather.GEOCODING_URL
    assert calls[1]["url"] == "https://h2a9cf3mhs.xy.qweatherapi.com/weather/v1/current/39.91/116.4"
    assert calls[1]["headers"]["X-QW-Api-Key"] == "key"
    assert calls[1]["params"]["localTime"] == "true"
    assert data["city"] == "中国 北京市 北京"
    assert data["temp"] == "8"
    assert data["feels_like"] == "6"
    assert data["condition"] == "晴"
    assert data["wind_dir"] == "西北风"
    assert data["humidity"] == "45"
    assert data["visibility"] == "20"
    assert "西北风 3 级" in weather.format_weather(data)


def test_get_weather_requires_api_host(monkeypatch) -> None:
    monkeypatch.setattr(weather, "get_settings", lambda: _settings(host=""))

    with pytest.raises(UpstreamError, match="QWEATHER_API_HOST"):
        weather.run_get_weather("北京")


def test_get_weather_unknown_city(monkeypatch) -> None:
    monkeypatch.setattr(weather, "get_settings", lambda: _settings())
    monkeypatch.setattr(weather.httpx, "get", lambda *a, **k: FakeResponse({"results": []}))

    with pytest.raises(UpstreamError, match="没有找到城市"):
        weather.run_get_weather("不存在的城市")


def test_get_weather_surfaces_error(monkeypatch) -> None:
    monkeypatch.setattr(weather, "get_settings", lambda: _settings())

    def fake_get(url: str, **kwargs: Any) -> FakeResponse:
        if "geocoding" in url:
            return FakeResponse(GEOCODING)
        return FakeResponse({"error": {"status": 401, "message": "invalid key"}})

    monkeypatch.setattr(weather.httpx, "get", fake_get)

    with pytest.raises(UpstreamError, match="invalid key"):
        weather.run_get_weather("北京")
