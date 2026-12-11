"""入库主流程（PostgreSQL + pgvector）：加载语料 → 分块 → 向量化 → 写入 PG。

与 Chroma 版 :mod:`app.services.rag.ingest` 的分块口径完全一致（复用
``build_records``），只是把目标存储换成 ``rag_chunks`` 表，并按批
向量化、按批写入，避免全量记录常驻内存。

用法::

    python -m app.services.rag.ingest_pg                    # 全量入库
    python -m app.services.rag.ingest_pg --limit 3          # 只跑 3 篇（试跑）
    python -m app.services.rag.ingest_pg --category 04      # 只跑某个类别
    python -m app.services.rag.ingest_pg --reset            # 先清空集合再写入
"""

from __future__ import annotations

import argparse
import time
from collections.abc import Callable
from typing import Any

from sqlalchemy.engine import Engine

from app.services.rag.chunker import Chunk, chunk_by_article, chunk_text
from app.services.rag.config import ChunkConfig
from app.services.rag.embedder import Embedder
from app.services.rag.ingest import ARTICLE_CATEGORIES, build_records
from app.services.rag.loader import iter_documents
from app.services.rag.pg_store import (
    DEFAULT_COLLECTION,
    count_chunks,
    ensure_schema,
    reset_collection,
    upsert_chunks,
    vector_literal,
)


def _to_row(record: dict[str, Any], collection: str, embedding: list[float]) -> dict[str, Any]:
    """把 ``build_records`` 的记录展开成一行 SQL 参数。"""
    return {
        "collection": collection,
        "id": record["id"],
        **record["metadata"],
        "text": record["document"],
        "embedding": vector_literal(embedding),
    }


def run(
    *,
    limit: int | None = None,
    category: str | None = None,
    reset: bool = False,
    collection: str = DEFAULT_COLLECTION,
    batch_size: int = 256,
    chunk_cfg: ChunkConfig | None = None,
    chunker: Callable[[str, ChunkConfig], list[Chunk]] | None = None,
    engine: Engine | None = None,
) -> dict[str, int]:
    """执行一次完整入库，返回 ``docs / chunks / written / total``。"""
    chunk_cfg = chunk_cfg or ChunkConfig()
    split = chunker or chunk_text
    started = time.perf_counter()

    print("[1/4] 加载嵌入模型 ...")
    embedder = Embedder()
    dimension = embedder.dimension
    print(f"      模型 {embedder.model_name} / 维度 {dimension}")

    print("[2/4] 检查表结构与索引 ...")
    ensure_schema(engine, dimension=dimension)
    if reset:
        deleted = reset_collection(collection, category=category, engine=engine)
        scope = f"类别 {category}" if category else "集合"
        print(f"      已清空{scope} {collection}（删除 {deleted} 块）")

    print("[3/4] 分块 + 向量化 + 写入 ...")
    n_docs = 0
    n_chunks = 0
    written = 0
    embed_seconds = 0.0
    buffer: list[dict[str, Any]] = []

    def flush() -> None:
        nonlocal written, embed_seconds
        if not buffer:
            return
        embed_started = time.perf_counter()
        vectors = embedder.encode_documents([record["document"] for record in buffer])
        embed_seconds += time.perf_counter() - embed_started
        rows = [
            _to_row(record, collection, vector)
            for record, vector in zip(buffer, vectors, strict=True)
        ]
        written += upsert_chunks(rows, engine=engine)
        buffer.clear()

    for doc in iter_documents(category=category, limit=limit):
        by_article = split is chunk_text and doc.category.startswith(ARTICLE_CATEGORIES)
        chunks = chunk_by_article(doc.body, chunk_cfg) if by_article else split(doc.body, chunk_cfg)
        if not chunks:
            continue

        n_docs += 1
        n_chunks += len(chunks)
        for record in build_records(doc, chunks):
            buffer.append(record)
            # 按块数而不是按篇数触发，避免遇到超长文档时一次性编码上千块
            if len(buffer) >= batch_size:
                flush()

        title = doc.title if len(doc.title) <= 20 else doc.title[:20] + "…"
        tag = "  [按条切分]" if by_article else ""
        print(f"      {doc.category}/{title}: {len(doc.body)} 字 → {len(chunks)} 块{tag}")

    flush()

    elapsed = time.perf_counter() - started
    total = count_chunks(collection, engine=engine)
    print(
        f"[4/4] 完成：{n_docs} 篇 / {n_chunks} 块，本次写入 {written} 块"
        f"（集合现有 {total} 块）；向量化 {embed_seconds:.1f}s，总耗时 {elapsed:.1f}s"
    )
    return {"docs": n_docs, "chunks": n_chunks, "written": written, "total": total}


def main() -> None:
    parser = argparse.ArgumentParser(description="将 rag_corpus 分块并存入 PostgreSQL(pgvector)")
    parser.add_argument("--limit", type=int, default=None, help="最多处理多少篇文档")
    parser.add_argument(
        "--category", type=str, default=None, help="只处理某个类别（目录名前缀，如 04）"
    )
    parser.add_argument("--reset", action="store_true", help="先清空集合再写入")
    parser.add_argument("--collection", type=str, default=DEFAULT_COLLECTION)
    parser.add_argument("--batch-size", type=int, default=256, help="每批向量化/写入的块数")
    defaults = ChunkConfig()
    parser.add_argument("--chunk-size", type=int, default=defaults.chunk_size)
    parser.add_argument("--overlap", type=int, default=defaults.overlap)
    args = parser.parse_args()

    run(
        limit=args.limit,
        category=args.category,
        reset=args.reset,
        collection=args.collection,
        batch_size=args.batch_size,
        chunk_cfg=ChunkConfig(chunk_size=args.chunk_size, overlap=args.overlap),
    )


if __name__ == "__main__":
    main()
