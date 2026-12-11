"""库版入库：分块交给 ``langchain-text-splitters``，向量化仍用 sentence-transformers。

与 :mod:`app.services.rag.ingest` 的唯一区别就是 ``chunker=chunk_text_lib``，
写入独立集合 ``rag_corpus_lib``，方便和自写版对比效果、互不覆盖。

用法::

    python -m app.services.rag.ingest_lib --limit 3            # 试跑 3 篇
    python -m app.services.rag.ingest_lib --reset              # 全量重建库版集合
    python -m app.services.rag.ingest_lib --category 04        # 只跑某个类别
"""

from __future__ import annotations

import argparse

from .chunker_lib import chunk_text_lib
from .config import ChunkConfig, CollectionConfig
from .ingest import run

DEFAULT_COLLECTION = "rag_corpus_lib"


def main() -> None:
    parser = argparse.ArgumentParser(description="库版分块（langchain-text-splitters）入库")
    parser.add_argument("--limit", type=int, default=None, help="最多处理多少篇文档")
    parser.add_argument("--category", type=str, default=None, help="只处理某个类别（如 04）")
    parser.add_argument("--reset", action="store_true", help="先清空集合再写入")
    parser.add_argument("--collection", type=str, default=DEFAULT_COLLECTION)
    defaults = ChunkConfig()
    parser.add_argument("--chunk-size", type=int, default=defaults.chunk_size)
    parser.add_argument("--overlap", type=int, default=defaults.overlap)
    args = parser.parse_args()

    run(
        limit=args.limit,
        category=args.category,
        reset=args.reset,
        chunk_cfg=ChunkConfig(chunk_size=args.chunk_size, overlap=args.overlap),
        coll_cfg=CollectionConfig(name=args.collection),
        chunker=chunk_text_lib,
    )


if __name__ == "__main__":
    main()
