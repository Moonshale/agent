"""BM25 稀疏检索：从 Chroma 读取分块建索引，供双路召回使用。

与向量检索互补：向量擅长语义近似，BM25 擅长关键词、法条编号等
精确匹配。索引按集合缓存到 ``data/bm25/<collection>.pkl``，
集合块数变化时自动重建。
"""

from __future__ import annotations

import logging
import pickle
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import jieba
import numpy as np
from rank_bm25 import BM25Okapi

from app.services.rag.config import DB_DIR

INDEX_DIR: Path = DB_DIR.parent / "bm25"

_CLEAN_RE = re.compile(r"[^\w\u4e00-\u9fff]+")

jieba.setLogLevel(logging.WARNING)


def tokenize(text: str) -> list[str]:
    """中英文混合分词：去标点 + jieba 搜索模式（细粒度，利于召回）。"""
    cleaned = _CLEAN_RE.sub(" ", text.lower())
    return [token for token in jieba.lcut_for_search(cleaned) if token.strip()]


@dataclass(slots=True)
class BM25Index:
    """一个集合的 BM25 索引，顺序与 Chroma 返回的 ids/documents 对齐。"""

    ids: list[str]
    documents: list[str]
    metadatas: list[dict[str, Any]]
    bm25: BM25Okapi | None

    def search(
        self,
        query: str,
        *,
        top_k: int = 20,
        category: str | None = None,
    ) -> list[dict[str, Any]]:
        """返回按 BM25 分数降序的命中，字段与向量检索结果对齐。"""
        tokens = tokenize(query)
        if not tokens or self.bm25 is None or not self.ids:
            return []

        scores = np.asarray(self.bm25.get_scores(tokens), dtype=np.float32)
        if category:
            keep = np.array([m.get("category") == category for m in self.metadatas])
            scores = np.where(keep, scores, -np.inf)

        k = min(top_k, len(scores))
        top = np.argpartition(-scores, k - 1)[:k]
        top = top[np.argsort(-scores[top])]

        hits: list[dict[str, Any]] = []
        for index in top:
            score = float(scores[int(index)])
            if not np.isfinite(score) or score <= 0:
                break
            hits.append(self._hit(int(index), score))
        return hits

    def _hit(self, index: int, score: float) -> dict[str, Any]:
        meta = self.metadatas[index]
        return {
            "id": self.ids[index],
            "score": score,
            "vector_score": None,
            "bm25_score": score,
            "distance": None,
            "title": meta.get("title", ""),
            "category": meta.get("category", ""),
            "chunk": f"{meta.get('chunk_index', 0) + 1}/{meta.get('chunk_total', 0)}",
            "text": self.documents[index],
            "source": "bm25",
        }


def _fetch_all(
    collection: Any,
    *,
    batch_size: int = 2000,
) -> tuple[list[str], list[str], list[dict[str, Any]]]:
    """分批读取集合内全部块，避免一次性拉取造成内存峰值。"""
    ids: list[str] = []
    documents: list[str] = []
    metadatas: list[dict[str, Any]] = []
    offset = 0
    while True:
        result = collection.get(
            limit=batch_size,
            offset=offset,
            include=["documents", "metadatas"],
        )
        batch_ids = result["ids"]
        if not batch_ids:
            break
        ids.extend(batch_ids)
        documents.extend(result["documents"] or [])
        metadatas.extend(result["metadatas"] or [])
        offset += len(batch_ids)
    return ids, documents, metadatas


_INDEX_CACHE: dict[str, tuple[int, BM25Index]] = {}


def load_index(collection: Any, name: str, *, force: bool = False) -> BM25Index:
    """加载（必要时构建）集合的 BM25 索引。

    用块数做缓存版本号：入库后块数变化会自动重建。首次构建需要
    对全部块分词，2.5 万块大约十几秒。同一进程内会复用已加载的
    索引对象，常驻服务不必每次查询都读一遍 pkl。
    """
    path = INDEX_DIR / f"{name}.pkl"
    count = collection.count()

    if not force:
        hit = _INDEX_CACHE.get(name)
        if hit is not None and hit[0] == count:
            return hit[1]

    index: BM25Index | None = None
    if not force and path.exists():
        try:
            with path.open("rb") as f:
                cached = pickle.load(f)
        except (pickle.PickleError, EOFError, AttributeError):
            cached = None
        if cached and cached.get("count") == count:
            index = BM25Index(
                ids=cached["ids"],
                documents=cached["documents"],
                metadatas=cached["metadatas"],
                bm25=BM25Okapi(cached["tokenized"]) if cached["tokenized"] else None,
            )

    if index is None:
        ids, documents, metadatas = _fetch_all(collection)
        tokenized = [tokenize(document) for document in documents]

        INDEX_DIR.mkdir(parents=True, exist_ok=True)
        with path.open("wb") as f:
            pickle.dump(
                {
                    "count": count,
                    "ids": ids,
                    "documents": documents,
                    "metadatas": metadatas,
                    "tokenized": tokenized,
                },
                f,
            )

        index = BM25Index(
            ids=ids,
            documents=documents,
            metadatas=metadatas,
            bm25=BM25Okapi(tokenized) if tokenized else None,
        )

    _INDEX_CACHE[name] = (count, index)
    return index
