"""检索服务：对 :mod:`app.services.rag` 的薄封装。

向量与 BM25 都走 PostgreSQL(pgvector)，嵌入模型是重资源，所以在
函数内部延迟导入，保证导入 FastAPI 应用本身足够轻。
"""

from __future__ import annotations

from typing import Any

from app.core.config import get_settings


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
    return hybrid_search_pg(
        text,
        top_k=top_k,
        category=category,
        collection_name=collection_name,
        rerank=settings.retrieval_rerank_enabled,
        rerank_candidates=settings.retrieval_rerank_candidates,
    )
