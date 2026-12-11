"""知识库检索工具。"""

from __future__ import annotations

from typing import Any

from langchain.tools import tool

from app.services.retrieval import search_documents


@tool
def search_docs(
    query: str,
    top_k: int = 5,
    category: str | None = None,
) -> list[dict[str, Any]]:
    """询问法律问题时在知识库中检索与问题相关的文档片段。"""
    return search_documents(query, top_k=top_k, category=category)
