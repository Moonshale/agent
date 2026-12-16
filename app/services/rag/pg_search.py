"""pgvector 检索：向量 + BM25 双路召回，RRF 融合（与 Chroma 版口径一致）。

BM25 索引复用 :mod:`app.services.rag.bm25_store`：``PgCollection`` 适配器
提供与 Chroma 相同的 ``count()`` / ``get()`` 接口，索引缓存到
``data/bm25/pg_<collection>.pkl``。

用法::

    python -m app.services.rag.pg_search "诉讼时效是多久"
    python -m app.services.rag.pg_search "TCP 三次握手" --category 05_网络协议标准
    python -m app.services.rag.pg_search "诉讼时效是多久" --vector-only
"""

from __future__ import annotations

import argparse
from typing import Any

from opentelemetry.trace import Status, StatusCode

from app.core.telemetry import get_tracer
from app.services.rag.bm25_store import load_index
from app.services.rag.embedder import Embedder
from app.services.rag.pg_store import DEFAULT_COLLECTION, PgCollection
from app.services.rag.pg_store import search as pg_vector_search
from app.services.rag.rerank import rerank_hits
from app.services.rag.search import _rrf_fuse

tracer = get_tracer(__name__)
_EMBEDDER: Embedder | None = None


def _get_embedder() -> Embedder:
    global _EMBEDDER
    if _EMBEDDER is None:
        _EMBEDDER = Embedder()
    return _EMBEDDER


def search(
    text: str,
    *,
    top_k: int = 5,
    category: str | None = None,
    collection_name: str | None = None,
) -> list[dict[str, Any]]:
    """仅向量检索（PG），保留用于对比与调试。"""
    collection = collection_name or DEFAULT_COLLECTION
    hits = pg_vector_search(
        _get_embedder().encode_query(text),
        top_k=top_k,
        category=category,
        collection=collection,
    )
    for rank, hit in enumerate(hits, 1):
        hit["rank"] = rank
    return hits


def hybrid_search_pg(
    text: str,
    *,
    top_k: int = 5,
    candidate_k: int = 20,
    category: str | None = None,
    collection_name: str | None = None,
    rrf_k: int = 60,
    min_vector_score: float = 0.55,
    rerank: bool = True,
    rerank_candidates: int = 8,
) -> list[dict[str, Any]]:
    """向量 + BM25 双路召回，各取 ``candidate_k`` 条后用 RRF 融合，可选精排。

    ``rerank`` 为真时对融合后的前 ``rerank_candidates`` 条做交叉编码器重打分，
    再截 ``top_k``。精排只改排序，不放松向量/BM25 的阈值过滤口径。
    """
    collection = collection_name or DEFAULT_COLLECTION

    with tracer.start_as_current_span("retrieval.recall") as span:
        span.set_attribute("retrieval.candidate_k", candidate_k)
        vector_hits = [
            hit
            for hit in pg_vector_search(
                _get_embedder().encode_query(text),
                top_k=candidate_k,
                category=category,
                collection=collection,
            )
            if float(hit["score"]) >= min_vector_score
        ]
        bm25_hits = load_index(PgCollection(collection), f"pg_{collection}").search(
            text,
            top_k=candidate_k,
            category=category,
        )
        fused = _rrf_fuse([vector_hits, bm25_hits], rrf_k=rrf_k)
        span.set_attribute("retrieval.vector_hits", len(vector_hits))
        span.set_attribute("retrieval.bm25_hits", len(bm25_hits))
        span.set_attribute("retrieval.fused", len(fused))

    if rerank:
        with tracer.start_as_current_span("retrieval.rerank") as span:
            span.set_attribute("retrieval.rerank.candidates", min(len(fused), rerank_candidates))
            try:
                fused = rerank_hits(text, fused, limit=rerank_candidates)
            except Exception as exc:
                span.record_exception(exc)
                span.set_status(Status(StatusCode.ERROR))
                raise
            span.set_attribute("retrieval.rerank.returned", len(fused))
    result = fused[:top_k]
    for rank, hit in enumerate(result, 1):
        hit["rank"] = rank
    return result


def _format_score(hit: dict[str, Any], *, hybrid: bool) -> str:
    if not hybrid:
        return f"相似度 {float(hit['score']):.4f}"
    text = f"融合 {float(hit['score']):.4f}"
    parts = []
    if hit.get("vector_score") is not None:
        parts.append(f"v={float(hit['vector_score']):.4f}")
    if hit.get("bm25_score") is not None:
        parts.append(f"b={float(hit['bm25_score']):.2f}")
    if hit.get("rerank_score") is not None:
        parts.append(f"r={float(hit['rerank_score']):.3f}")
    if parts:
        text += f"（{' '.join(parts)}）"
    return text


def main() -> None:
    parser = argparse.ArgumentParser(description="在 PostgreSQL(pgvector) 里做双路检索")
    parser.add_argument("query", type=str, help="查询文本")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--category", type=str, default=None)
    parser.add_argument("--collection", type=str, default=DEFAULT_COLLECTION)
    parser.add_argument("--candidate-k", type=int, default=20, help="每路召回候选数")
    parser.add_argument("--min-score", type=float, default=0.55)
    parser.add_argument("--vector-only", action="store_true", help="只走向量检索")
    parser.add_argument("--no-rerank", action="store_true", help="关闭交叉编码器精排")
    parser.add_argument("--rerank-candidates", type=int, default=8, help="送精排的候选数")
    parser.add_argument("--max-chars", type=int, default=500)
    args = parser.parse_args()

    hybrid = not args.vector_only
    if hybrid:
        hits = hybrid_search_pg(
            args.query,
            top_k=args.top_k,
            candidate_k=args.candidate_k,
            category=args.category,
            collection_name=args.collection,
            min_vector_score=args.min_score,
            rerank=not args.no_rerank,
            rerank_candidates=args.rerank_candidates,
        )
    else:
        hits = search(
            args.query,
            top_k=args.top_k,
            category=args.category,
            collection_name=args.collection,
        )

    if not hits:
        print("没有命中。是不是还没入库？先跑 python -m app.services.rag.ingest_pg")
        return

    mode = "双路召回" if hybrid else "仅向量"
    print(f"\n查询：{args.query}  模式：{mode}  存储：PostgreSQL\n")
    for hit in hits:
        text = str(hit["text"]).replace("\n", " ")
        if len(text) > args.max_chars:
            text = text[: args.max_chars] + "…"
        print(
            f"{hit['rank']}. {_format_score(hit, hybrid=hybrid)}  "
            f"[{hit['category']}] {hit['title']}  块 {hit['chunk']}  来源 {hit['source']}"
        )
        print(f"   {text}\n")


if __name__ == "__main__":
    main()
