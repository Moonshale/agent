"""入库主流程：加载语料 → 分块 → 向量化 → 写入 Chroma。

用法::

    python -m app.services.rag.ingest                    # 全量入库
    python -m app.services.rag.ingest --limit 3          # 只跑 3 篇（试跑）
    python -m app.services.rag.ingest --category 04      # 只跑某个类别
    python -m app.services.rag.ingest --reset            # 清空集合重建
"""

from __future__ import annotations

import argparse
import time
from collections.abc import Callable, Iterator
from typing import Any

from app.services.rag.chunker import Chunk, chunk_by_article, chunk_text
from app.services.rag.config import ChunkConfig, CollectionConfig
from app.services.rag.embedder import Embedder
from app.services.rag.loader import Document, iter_documents
from app.services.rag.store import get_client, get_collection, stats, upsert_chunks

# 这些类别里「第X条」是天然的最小检索单元，按条切块（一条一块、不跨条）
ARTICLE_CATEGORIES = ("10_法律法规",)


def build_records(doc: Document, chunks: list[Chunk]) -> Iterator[dict[str, Any]]:
    """把一篇文档的块转成待入库记录（id / document / metadata）。"""
    total = len(chunks)
    for chunk in chunks:
        yield {
            # 确定性 ID：同一篇同一块重复入库会覆盖，不会重复计数
            "id": f"{doc.doc_id}#{chunk.index:04d}",
            "document": chunk.text,
            "metadata": {
                "doc_id": doc.doc_id,
                "title": doc.title,
                "category": doc.category,
                "source": doc.source[:500],
                "license": doc.license[:200],
                "chunk_index": chunk.index,
                "chunk_total": total,
                "start_char": chunk.start,
                "chars": len(chunk.text),
            },
        }


def run(
    *,
    limit: int | None = None,
    category: str | None = None,
    reset: bool = False,
    chunk_cfg: ChunkConfig | None = None,
    coll_cfg: CollectionConfig | None = None,
    chunker: Callable[[str, ChunkConfig], list[Chunk]] | None = None,
) -> dict[str, int]:
    """执行一次完整入库，返回统计信息。

    Args:
        chunker: 分块函数 ``(text, cfg) -> list[Chunk]``。默认用自写的
            :func:`app.services.rag.chunker.chunk_text`；传入
            :func:`app.services.rag.chunker_lib.chunk_text_lib` 即切换成库版。
            ``ARTICLE_CATEGORIES`` 里的类别会先按「第X条」切块，不受此项影响。
    """
    chunk_cfg = chunk_cfg or ChunkConfig()
    coll_cfg = coll_cfg or CollectionConfig()
    split = chunker or chunk_text

    started = time.perf_counter()
    print("[1/3] 加载嵌入模型 ...")
    embedder = Embedder()
    print(f"      模型 {embedder.model_name} / 维度 {embedder.dimension}")

    client = get_client()
    collection = get_collection(client, coll_cfg, reset=reset)
    if reset:
        print(f"      已重置集合 {coll_cfg.name}")

    print("[2/3] 加载并分块 ...")
    n_docs = 0
    n_chunks = 0
    records: list[dict[str, Any]] = []

    for doc in iter_documents(category=category, limit=limit):
        by_article = split is chunk_text and doc.category.startswith(ARTICLE_CATEGORIES)
        chunks = chunk_by_article(doc.body, chunk_cfg) if by_article else split(doc.body, chunk_cfg)
        if not chunks:
            continue
        n_docs += 1
        n_chunks += len(chunks)
        records.extend(build_records(doc, chunks))
        title = doc.title if len(doc.title) <= 20 else doc.title[:20] + "…"
        tag = "  [按条切分]" if by_article else ""
        print(f"      {doc.category}/{title}: {len(doc.body)} 字 → {len(chunks)} 块{tag}")

    if not records:
        print("没有可用文档，退出。")
        return {"docs": 0, "chunks": 0, "written": 0}

    print(f"      合计 {n_docs} 篇 / {n_chunks} 块，平均 {n_chunks / n_docs:.1f} 块/篇")

    print("[3/3] 向量化并写入 ...")
    embed_started = time.perf_counter()
    embeddings = embedder.encode_documents([r["document"] for r in records])
    for record, embedding in zip(records, embeddings, strict=True):
        record["embedding"] = embedding
    embed_seconds = time.perf_counter() - embed_started

    written = upsert_chunks(collection, records, batch_size=coll_cfg.batch_size)

    elapsed = time.perf_counter() - started
    total = stats(collection)["chunks"]
    print(
        f"      完成：写入 {written} 块（集合现有 {total} 块）；"
        f"向量化 {embed_seconds:.1f}s，总耗时 {elapsed:.1f}s"
    )
    return {"docs": n_docs, "chunks": n_chunks, "written": written}


def main() -> None:
    parser = argparse.ArgumentParser(description="将 rag_corpus 分块并存入 Chroma")
    parser.add_argument("--limit", type=int, default=None, help="最多处理多少篇文档")
    parser.add_argument(
        "--category", type=str, default=None, help="只处理某个类别（目录名前缀，如 04）"
    )
    parser.add_argument("--reset", action="store_true", help="先清空集合再写入")
    defaults = ChunkConfig()
    parser.add_argument("--chunk-size", type=int, default=defaults.chunk_size)
    parser.add_argument("--overlap", type=int, default=defaults.overlap)
    args = parser.parse_args()

    run(
        limit=args.limit,
        category=args.category,
        reset=args.reset,
        chunk_cfg=ChunkConfig(chunk_size=args.chunk_size, overlap=args.overlap),
    )


if __name__ == "__main__":
    main()
