"""联网搜索工具（博查 Web Search API）。"""

from __future__ import annotations

from typing import Any

import httpx
from langchain.tools import tool

from app.core.config import get_settings
from app.core.exceptions import UpstreamError

MAX_RESULTS = 5
BOCHA_SEARCH_PATH = "/v1/web-search"
BOCHA_COUNT_LIMIT = 10
TIMEOUT_SECONDS = 20


def run_web_search(query: str, max_results: int = MAX_RESULTS) -> list[dict[str, Any]]:
    """调用博查搜索网页，返回统一结构的结果列表。"""
    settings = get_settings()
    api_key = settings.bocha_api_key.get_secret_value()
    if not api_key:
        raise UpstreamError("未配置 BOCHA_API_KEY，请在 .env 或环境变量中设置")

    payload = {
        "query": query,
        "summary": True,
        "freshness": "noLimit",
        "count": max(1, min(max_results, BOCHA_COUNT_LIMIT)),
    }
    response = httpx.post(
        settings.bocha_base_url.rstrip("/") + BOCHA_SEARCH_PATH,
        json=payload,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        timeout=TIMEOUT_SECONDS,
    )
    if response.status_code != 200:
        try:
            body = response.json()
            detail = body.get("message") or body.get("msg") or response.text
        except ValueError:
            detail = response.text
        raise UpstreamError(f"博查搜索失败（{response.status_code}）：{detail}")

    body = response.json()
    if body.get("code") != 200:
        message = body.get("message") or body.get("msg") or body.get("code")
        raise UpstreamError(f"博查搜索失败：{message}")

    pages = (body.get("data") or {}).get("webPages") or {}
    return [
        {
            "rank": i,
            "title": row.get("name") or "",
            "url": row.get("url") or "",
            "snippet": row.get("summary") or row.get("snippet") or "",
        }
        for i, row in enumerate(pages.get("value") or [], 1)
    ]


@tool
def web_search(query: str, max_results: int = MAX_RESULTS) -> list[dict[str, Any]]:
    """知识库没有检索到相关内容时，联网搜索公开网页补充信息。"""
    return run_web_search(query, max_results=max_results)
