"""天气查询工具（和风天气 QWeather 实时天气 v1 + Open-Meteo 地理编码）。

- 城市名 → 经纬度：``https://geocoding-api.open-meteo.com/v1/search``（免 key）；
  和风天气的 GeoAPI 在本账号上被安全限制拦截（403），因此不用它。
- 实时天气：``GET /weather/v1/current/{latitude}/{longitude}``
  文档：https://dev.qweather.com/docs/api/weather/weather-current/
  身份认证用 API KEY：请求头 ``X-QW-Api-Key``，API Host 为账号专属域名。
"""

from __future__ import annotations

from typing import Any

import httpx
from langchain.tools import tool

from app.core.config import get_settings
from app.core.exceptions import UpstreamError

TIMEOUT_SECONDS = 15
GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
WEATHER_NOW_PATH = "/weather/v1/current/{latitude}/{longitude}"

# 方位代码 → 中文风向
COMPASS_NAMES = {
    "n": "北风",
    "nne": "北东北风",
    "ne": "东北风",
    "ene": "东东北风",
    "e": "东风",
    "ese": "东东南风",
    "se": "东南风",
    "sse": "南东南风",
    "s": "南风",
    "ssw": "南西南风",
    "sw": "西南风",
    "wsw": "西西南风",
    "w": "西风",
    "wnw": "西西北风",
    "nw": "西北风",
    "nnw": "北西北风",
    "none": "无持续风向",
    "vrb": "风向不定",
}

PRECIPITATION_NAMES = {
    "rain": "雨",
    "snow": "雪",
    "ice": "冰粒或冻雨",
    "mixed": "混合降水",
}


def _request(path: str, params: dict[str, Any]) -> dict[str, Any]:
    settings = get_settings()
    api_key = settings.qweather_api_key.get_secret_value()
    if not api_key:
        raise UpstreamError("未配置 QWEATHER_API_KEY，请在 .env 或环境变量中设置")
    host = settings.qweather_api_host.strip().removeprefix("https://").rstrip("/")
    if not host:
        raise UpstreamError(
            "未配置 QWEATHER_API_HOST（形如 h2a9cf3mhs.xy.qweatherapi.com，"
            "在和风天气控制台「设置」中查看）"
        )

    response = httpx.get(
        f"https://{host}{path}",
        params={"lang": "zh", **params},
        headers={"X-QW-Api-Key": api_key},
        timeout=TIMEOUT_SECONDS,
    )
    if response.status_code != 200:
        detail = response.text[:200] or response.reason_phrase
        raise UpstreamError(f"和风天气请求失败（{response.status_code}）：{detail}")

    body = response.json()
    if body.get("error"):
        raise UpstreamError(f"和风天气返回错误：{body['error']}")
    return body


def geocode_city(city: str) -> dict[str, Any]:
    """城市名 → 经纬度及行政区名称。"""
    response = httpx.get(
        GEOCODING_URL,
        params={"name": city, "count": 1, "language": "zh", "format": "json"},
        timeout=TIMEOUT_SECONDS,
    )
    if response.status_code != 200:
        detail = response.text[:200] or response.reason_phrase
        raise UpstreamError(f"城市解析失败（{response.status_code}）：{detail}")
    results = (response.json() or {}).get("results") or []
    if not results:
        raise UpstreamError(f"没有找到城市：{city}，请换一个更常见的城市名")
    return results[0]


def _round(value: Any, digits: int = 2) -> str:
    try:
        return f"{round(float(value), digits):g}"
    except (TypeError, ValueError):
        return ""


def run_get_weather(city: str) -> dict[str, Any]:
    """查询某城市实时天气，返回结构化字段。"""
    location = geocode_city(city)
    latitude = _round(location.get("latitude"))
    longitude = _round(location.get("longitude"))
    body = _request(
        WEATHER_NOW_PATH.format(latitude=latitude, longitude=longitude),
        {"localTime": "true"},
    )

    wind = body.get("wind") or {}
    precipitation = body.get("precipitation") or {}
    parts = (location.get("country"), location.get("admin1"), location.get("name") or city)
    return {
        "city": " ".join(dict.fromkeys(part for part in parts if part)),
        "latitude": latitude,
        "longitude": longitude,
        "obs_time": body.get("validTime") or "",
        "condition": (body.get("condition") or {}).get("text") or "",
        "temp": _round((body.get("temperature") or {}).get("value"), 1),
        "temp_unit": (body.get("temperature") or {}).get("unit") or "°C",
        "feels_like": _round((body.get("feelsLike") or {}).get("value"), 1),
        "wind_dir": COMPASS_NAMES.get(str((wind.get("direction") or {}).get("compass")), ""),
        "wind_scale": wind.get("scale") if wind.get("scale") is not None else "",
        "wind_speed": _round((wind.get("speed") or {}).get("value"), 1),
        "humidity": _round(float(body.get("humidity") or 0) * 100, 0),
        "precip_type": PRECIPITATION_NAMES.get(str(precipitation.get("type")), ""),
        "precip": _round((precipitation.get("amount") or {}).get("value"), 1),
        "pressure": _round((body.get("pressure") or {}).get("value"), 1),
        "visibility": _round(float((body.get("visibility") or {}).get("value") or 0) / 1000, 1),
    }


def format_weather(data: dict[str, Any]) -> str:
    """把天气数据转成一段可读文本，供模型和来源卡片使用。"""
    precip = data.get("precip_type") or "无降水"
    return (
        f"{data['city']} 实时天气（{data['obs_time']}）：{data['condition']}，"
        f"气温 {data['temp']}{data['temp_unit']}，体感 {data['feels_like']}{data['temp_unit']}，"
        f"{data['wind_dir']} {data['wind_scale']} 级（{data['wind_speed']}m/s），"
        f"湿度 {data['humidity']}%，{precip}，1 小时降水量 {data['precip']}mm，"
        f"气压 {data['pressure']}hPa，能见度 {data['visibility']}km。"
    )


@tool
def get_weather(city: str) -> dict[str, Any]:
    """查询某个城市的实时天气（气温、体感、天气现象、风向风力、湿度、降水、能见度）。

    参数 city 用中文城市名，例如“北京”“杭州”“深圳”。
    实时天气、要不要带伞、穿什么衣服这类问题优先用它。
    """
    return run_get_weather(city)
