"""检索服务：对 :mod:`app.services.rag` 的薄封装。

向量与 BM25 都走 PostgreSQL(pgvector)，嵌入模型是重资源，所以在
函数内部延迟导入，保证导入 FastAPI 应用本身足够轻。
"""

from __future__ import annotations

import time
from functools import lru_cache
from typing import Any

from opentelemetry.trace import Status, StatusCode

from app.core.config import get_settings
from app.core.telemetry import get_meter, get_tracer

tracer = get_tracer(__name__)


@lru_cache(maxsize=1)
def _instruments() -> tuple[Any, Any]:
    meter = get_meter(__name__)
    return (
        meter.create_counter("retrieval.requests", unit="1", description="检索请求数"),
        meter.create_histogram("retrieval.duration", unit="s", description="检索耗时"),
    )


def search_documents(
    text: str,
    *,
    top_k: int = 5,
    category: str | None = None,
    collection_name: str | None = None,
) -> list[dict[str, Any]]:
    """向量 + BM25 双路召回，返回带 rank/title/category/chunk/text 的片段列表。"""
    from app.services.rag.pg_search import hybrid_search_pg

    settings = get_settings()
    counter, duration = _instruments()
    started = time.perf_counter()
    with tracer.start_as_current_span("retrieval.search") as span:
        # 只记录元数据，不记录查询正文
        span.set_attribute("retrieval.query_chars", len(text))
        span.set_attribute("retrieval.top_k", top_k)
        if category:
            span.set_attribute("retrieval.category", category)
        span.set_attribute("retrieval.rerank", settings.retrieval_rerank_enabled)
        try:
            hits = hybrid_search_pg(
                text,
                top_k=top_k,
                category=category,
                collection_name=collection_name,
                rerank=settings.retrieval_rerank_enabled,
                rerank_candidates=settings.retrieval_rerank_candidates,
            )
        except Exception as exc:
            span.record_exception(exc)
            span.set_status(Status(StatusCode.ERROR))
            counter.add(1, {"outcome": "error"})
            raise
        span.set_attribute("retrieval.hits", len(hits))
        counter.add(1, {"outcome": "ok"})
        duration.record(time.perf_counter() - started)
        return hits
