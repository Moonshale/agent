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
    """在本地知识库中检索与问题相关的资料片段。

    涉及业务资料、政策法规、企业内部文档等具体事实时优先使用；
    返回空列表表示知识库没有匹配，可改用 web_search 联网搜索。
    """
    return search_documents(query, top_k=top_k, category=category)
