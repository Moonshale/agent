"""检索验证：向量 + BM25 双路召回，用 RRF 融合排序。

用法::

    python -m app.services.rag.search "唐朝的科举制度"
    python -m app.services.rag.search "诉讼时效是多久" --top-k 5
    python -m app.services.rag.search "诉讼时效是多久" --vector-only      # 对比单路
    python -m app.services.rag.search "TCP 三次握手" --category 05_网络协议标准
"""

from __future__ import annotations

import argparse
from typing import Any

from app.services.rag.bm25_store import load_index
from app.services.rag.config import CollectionConfig
from app.services.rag.embedder import Embedder
from app.services.rag.rerank import rerank_hits
from app.services.rag.store import get_client, get_collection, query

_EMBEDDER: Embedder | None = None
_COLLECTIONS: dict[str, Any] = {}


def _get_embedder() -> Embedder:
    """进程内复用嵌入模型，避免每次查询都重新加载权重。"""
    global _EMBEDDER
    if _EMBEDDER is None:
        _EMBEDDER = Embedder()
    return _EMBEDDER


def _get_collection(name: str) -> Any:
    """进程内复用 Chroma 集合句柄。"""
    collection = _COLLECTIONS.get(name)
    if collection is None:
        collection = get_collection(get_client(), CollectionConfig(name=name))
        _COLLECTIONS[name] = collection
    return collection


def _vector_hits(result: dict[str, Any]) -> list[dict[str, Any]]:
    """把 Chroma 原始结果转成统一结构（id / 分数 / 元信息 / 正文）。"""
    hits: list[dict[str, Any]] = []
    ids = result["ids"][0]
    documents = result["documents"][0]
    metadatas = result["metadatas"][0]
    distances = result["distances"][0]
    for doc_id, doc, meta, distance in zip(ids, documents, metadatas, distances, strict=True):
        score = 1.0 - float(distance)  # cosine 距离转相似度
        hits.append(
            {
                "id": doc_id,
                "score": score,
                "vector_score": score,
                "bm25_score": None,
                "distance": float(distance),
                "title": meta.get("title", ""),
                "category": meta.get("category", ""),
                "chunk": f"{meta.get('chunk_index', 0) + 1}/{meta.get('chunk_total', 0)}",
                "text": doc,
                "source": "vector",
            }
        )
    return hits


def search(
    text: str,
    *,
    top_k: int = 5,
    category: str | None = None,
    collection_name: str | None = None,
) -> list[dict[str, Any]]:
    """仅向量检索，保留用于对比与调试。"""
    coll_cfg = CollectionConfig(name=collection_name) if collection_name else CollectionConfig()
    collection = _get_collection(coll_cfg.name)

    where = {"category": category} if category else None
    result = query(collection, _get_embedder().encode_query(text), top_k=top_k, where=where)

    hits = _vector_hits(result)
    for rank, hit in enumerate(hits, 1):
        hit["rank"] = rank
    return hits


def _rrf_fuse(ranked_lists: list[list[dict[str, Any]]], *, rrf_k: int = 60) -> list[dict[str, Any]]:
    """Reciprocal Rank Fusion：只按各路排名融合，避免分数尺度不可比。"""
    merged: dict[str, dict[str, Any]] = {}
    for hits in ranked_lists:
        for position, hit in enumerate(hits, 1):
            key = str(hit["id"])
            item = merged.get(key)
            if item is None:
                item = dict(hit)
                item["score"] = 0.0
                item["sources"] = set()
                merged[key] = item
            item["score"] += 1.0 / (rrf_k + position)
            item["sources"].add(str(hit["source"]))
            if hit.get("vector_score") is not None:
                item["vector_score"] = hit["vector_score"]
            if hit.get("bm25_score") is not None:
                item["bm25_score"] = hit["bm25_score"]

    fused = sorted(merged.values(), key=lambda item: float(item["score"]), reverse=True)
    for item in fused:
        item["source"] = "+".join(sorted(item.pop("sources")))
    return fused


def hybrid_search(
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

    Args:
        candidate_k: 每路召回条数。比最终 ``top_k`` 大，给融合留候选。
        rrf_k: RRF 平滑常数，常用 60。
        min_vector_score: 向量路最低余弦相似度。HNSW 迷路时会把无关块
            以 0.5 左右的分送进来，先过滤掉再融合，避免它们靠排名
            拿到和正确结果相同的 RRF 分。
        rerank: 是否对融合结果做交叉编码器重打分。只改排序，不放松上面的门槛。
        rerank_candidates: 送精排的候选数，精排是逐对推理，越多越慢。
    """
    embedder = _get_embedder()
    coll_cfg = CollectionConfig(name=collection_name) if collection_name else CollectionConfig()
    collection = _get_collection(coll_cfg.name)

    where = {"category": category} if category else None
    result = query(collection, embedder.encode_query(text), top_k=candidate_k, where=where)
    vector_hits = [hit for hit in _vector_hits(result) if float(hit["score"]) >= min_vector_score]

    bm25_hits = load_index(collection, coll_cfg.name).search(
        text,
        top_k=candidate_k,
        category=category,
    )

    fused = _rrf_fuse([vector_hits, bm25_hits], rrf_k=rrf_k)
    if rerank:
        fused = rerank_hits(text, fused, limit=rerank_candidates)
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
    parser = argparse.ArgumentParser(description="在 rag_corpus 集合里做向量 + BM25 双路检索")
    parser.add_argument("query", type=str, help="查询文本")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--category", type=str, default=None)
    parser.add_argument(
        "--collection",
        type=str,
        default=None,
        help="集合名，默认 rag_corpus；库版分块的结果在 rag_corpus_lib",
    )
    parser.add_argument("--candidate-k", type=int, default=20, help="每路召回候选数")
    parser.add_argument(
        "--min-score",
        type=float,
        default=0.55,
        help="向量路最低余弦相似度，低于它的候选不参与融合",
    )
    parser.add_argument("--vector-only", action="store_true", help="只走向量检索，用于对比")
    parser.add_argument("--no-rerank", action="store_true", help="关闭交叉编码器精排")
    parser.add_argument("--rerank-candidates", type=int, default=8, help="送精排的候选数")
    parser.add_argument("--max-chars", type=int, default=500, help="每条结果最多显示多少字")
    args = parser.parse_args()

    hybrid = not args.vector_only
    if hybrid:
        hits = hybrid_search(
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
        print("没有命中。是不是还没入库？先跑 python -m app.services.rag.ingest")
        return

    mode = "双路召回" if hybrid else "仅向量"
    print(f"\n查询：{args.query}  模式：{mode}\n")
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
