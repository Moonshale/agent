"""交叉编码器精排：对少量候选逐对打分，把粗排的序重新排一遍。

双塔（嵌入模型）先把每段文本压成一个向量，两者只在内积那一步相遇，
短句和长块的分数都容易挤在窄区间；交叉编码器把「查询-候选」拼成一个序列
过同一个 Transformer，注意力可以跨两侧直接比对，因此能把相关与无关拉开。

代价是每对候选都要单独前向，结果又条件于具体查询、无法预先算好存下来，
所以只能用在粗排之后的十几条候选上。
"""

from __future__ import annotations

import logging
from functools import lru_cache
from typing import Any

from app.services.rag.config import RERANK_MODEL_MAX_LENGTH, RERANK_MODEL_NAME

logger = logging.getLogger(__name__)

# 候选批量前向，比逐条 predict 快一个数量级
RERANK_BATCH_SIZE = 8


@lru_cache(maxsize=1)
def _reranker() -> Any:
    """精排模型是重资源（约 1.1GB），首次精排时才加载，进程内复用。"""
    from sentence_transformers import CrossEncoder

    return CrossEncoder(
        RERANK_MODEL_NAME,
        device="cpu",
        max_length=RERANK_MODEL_MAX_LENGTH,
        # 不整份复制权重，把加载峰值压到原来的六成左右；
        # 本机空闲内存不到 4GB 时，默认加载方式会直接 MemoryError
        model_kwargs={"low_cpu_mem_usage": True},
    )


def rerank_scores(query: str, texts: list[str]) -> list[float] | None:
    """返回 0-1 的相关概率；模型缺失或推理失败时返回 None，由调用方回退。

    ``CrossEncoder.predict`` 对单标签模型默认已经过 sigmoid（``activation_fn``），
    这里只做截断，不能再套一次 sigmoid，否则分数会被压到 0.5 附近。
    """
    if not texts:
        return []
    try:
        raw = _reranker().predict(
            [(query, text) for text in texts],
            batch_size=RERANK_BATCH_SIZE,
            show_progress_bar=False,
        )
    except Exception:
        logger.warning("精排不可用，回退粗排结果", exc_info=True)
        return None
    return [min(max(float(value), 0.0), 1.0) for value in raw]


def rerank_hits(
    query: str,
    hits: list[dict[str, Any]],
    *,
    limit: int = 8,
) -> list[dict[str, Any]]:
    """按精排概率重排前 ``limit`` 条命中，池外命中保持原序追加在后。

    精排不可用时原样返回，行为退化成粗排结果。命中的 ``text`` 字段被送去打分，
    概率写回 ``rerank_score`` 便于排查，不参与后续的阈值过滤。
    """
    if not hits:
        return hits
    pool = hits[:limit] if limit > 0 else list(hits)
    probs = rerank_scores(query, [str(hit.get("text") or "") for hit in pool])
    if probs is None:
        return hits
    ranked = sorted(
        zip(probs, pool, strict=True), key=lambda pair: pair[0], reverse=True
    )
    for prob, hit in ranked:
        hit["rerank_score"] = prob
    return [hit for _, hit in ranked] + hits[len(pool) :]
