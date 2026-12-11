"""Chroma 向量库层：建集合 / 写入 / 检索 / 统计。

关键设计：**向量在外部算好再传进来**（``embedding_function=None``）。
这样 Chroma 不会自己再加载一遍 sentence-transformers，避免
「入库用一个模型、查询用另一个模型」的隐性错配，也省一份内存。
"""

from __future__ import annotations

import contextlib
from collections.abc import Sequence
from typing import Any

import chromadb

from app.services.rag.config import DB_DIR, CollectionConfig


def get_client(path: str | None = None) -> chromadb.ClientAPI:
    """打开本地持久化客户端（数据落在 ``data/chroma``）。"""
    return chromadb.PersistentClient(path=str(path or DB_DIR))


def get_collection(
    client: chromadb.ClientAPI,
    cfg: CollectionConfig | None = None,
    *,
    reset: bool = False,
) -> chromadb.Collection:
    """获取（或创建）集合；``reset=True`` 先删后建。

    集合用余弦距离：bge 的向量已归一化，cosine 与内积等价，
    但 cosine 的 ``distance`` 更好解释（0 表示完全一致）。
    """
    cfg = cfg or CollectionConfig()
    if reset:
        with contextlib.suppress(Exception):  # 集合不存在时 Chroma 会抛异常
            client.delete_collection(cfg.name)

    return client.get_or_create_collection(
        name=cfg.name,
        embedding_function=None,
        metadata={"hnsw:space": cfg.distance},
    )


def upsert_chunks(
    collection: chromadb.Collection,
    records: Sequence[dict[str, Any]],
    *,
    batch_size: int = 256,
) -> int:
    """批量写入（``upsert`` 保证重复执行不产生脏数据）。

    Args:
        records: 每项形如 ``{"id": str, "document": str,
            "embedding": list[float], "metadata": dict}``。
        batch_size: 每批条数，过大容易撑爆内存/请求体。

    Returns:
        实际写入条数。
    """
    written = 0
    for start in range(0, len(records), batch_size):
        batch = records[start : start + batch_size]
        collection.upsert(
            ids=[r["id"] for r in batch],
            documents=[r["document"] for r in batch],
            embeddings=[r["embedding"] for r in batch],
            metadatas=[r["metadata"] for r in batch],
        )
        written += len(batch)
    return written


def query(
    collection: chromadb.Collection,
    embedding: list[float],
    *,
    top_k: int = 5,
    where: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """按向量检索，返回 Chroma 原始结果（ids/documents/metadatas/distances）。"""
    return collection.query(
        query_embeddings=[embedding],
        n_results=top_k,
        where=where or None,
        include=["documents", "metadatas", "distances"],
    )


def stats(collection: chromadb.Collection) -> dict[str, int]:
    """返回集合内块数量。"""
    return {"chunks": collection.count()}
