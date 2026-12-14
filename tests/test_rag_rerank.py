"""精排测试：交叉编码器打分口径与检索链路的重排编排。"""

from __future__ import annotations

from typing import Any

from app.services.rag import pg_search
from app.services.rag import rerank as rerank_module
from app.services.rag.rerank import rerank_hits, rerank_scores


class FakeCrossEncoder:
    """返回预置分数的假模型，同时记录收到多少对输入。"""

    def __init__(self, values: list[float]) -> None:
        self.values = values
        self.calls: list[list[tuple[str, str]]] = []

    def predict(self, pairs, **kwargs):
        self.calls.append(list(pairs))
        return self.values


def _patch_model(monkeypatch, values: list[float]) -> FakeCrossEncoder:
    model = FakeCrossEncoder(values)
    monkeypatch.setattr(rerank_module, "_reranker", lambda: model)
    return model


def _hit(hit_id: str, text: str, *, score: float = 0.9, **extra: Any) -> dict[str, Any]:
    hit = {
        "id": hit_id,
        "score": score,
        "text": text,
        "title": f"标题{hit_id}",
        "category": "测试",
        "chunk": 1,
        "chunk_total": 1,
        "source": "vector",
    }
    hit.update(extra)
    return hit


class FakeEmbedder:
    def encode_query(self, text: str) -> list[float]:
        return [1.0, 0.0]


class FakeIndex:
    def __init__(self, hits: list[dict[str, Any]]) -> None:
        self.hits = hits

    def search(self, text: str, *, top_k: int, category: str | None = None):
        return list(self.hits)


def test_rerank_scores_returns_probabilities_as_is(monkeypatch) -> None:
    model = _patch_model(monkeypatch, [0.9, 0.05])

    # predict 已过 sigmoid，不能再套一层，否则 0.9 会变成 0.71
    scores = rerank_scores("我是谁", ["用户叫小明", "今天天气怎么样"])

    assert scores == [0.9, 0.05]
    # 候选作为一批送进模型，不是逐条 predict
    assert len(model.calls[0]) == 2


def test_rerank_scores_returns_none_when_model_missing(monkeypatch) -> None:
    def boom():
        raise RuntimeError("模型缺失")

    monkeypatch.setattr(rerank_module, "_reranker", boom)

    assert rerank_scores("我是谁", ["用户叫小明"]) is None
    assert rerank_scores("我是谁", []) == []


def test_rerank_hits_reorders_pool(monkeypatch) -> None:
    hits = [_hit("a", "甲"), _hit("b", "乙"), _hit("c", "丙")]
    _patch_model(monkeypatch, [0.1, 0.8, 0.5])

    ranked = rerank_hits("问题", hits, limit=3)

    assert [hit["id"] for hit in ranked] == ["b", "c", "a"]
    assert [hit["rerank_score"] for hit in ranked] == [0.8, 0.5, 0.1]


def test_rerank_hits_keeps_tail_outside_pool(monkeypatch) -> None:
    hits = [_hit("a", "甲"), _hit("b", "乙"), _hit("c", "丙")]
    model = _patch_model(monkeypatch, [0.2, 0.9])

    ranked = rerank_hits("问题", hits, limit=2)

    # 只给前两条打分，池外那条保持原序跟在后面
    assert [hit["id"] for hit in ranked] == ["b", "a", "c"]
    assert "rerank_score" not in ranked[2]
    assert len(model.calls[0]) == 2


def test_rerank_hits_falls_back_when_model_missing(monkeypatch) -> None:
    hits = [_hit("a", "甲"), _hit("b", "乙")]
    monkeypatch.setattr(rerank_module, "rerank_scores", lambda query, texts: None)

    ranked = rerank_hits("问题", hits)

    assert [hit["id"] for hit in ranked] == ["a", "b"]
    assert all("rerank_score" not in hit for hit in ranked)


def _patch_search(monkeypatch, vector_hits, bm25_hits) -> None:
    monkeypatch.setattr(pg_search, "_get_embedder", lambda: FakeEmbedder())
    monkeypatch.setattr(pg_search, "pg_vector_search", lambda *a, **k: vector_hits)
    monkeypatch.setattr(pg_search, "PgCollection", lambda name: name)
    monkeypatch.setattr(pg_search, "load_index", lambda *a, **k: FakeIndex(bm25_hits))


def test_hybrid_search_pg_reranks_before_top_k(monkeypatch) -> None:
    _patch_search(
        monkeypatch,
        [_hit("a", "甲", score=0.9), _hit("b", "乙", score=0.8)],
        [_hit("c", "丙", score=1.0, source="bm25", bm25_score=30.0)],
    )
    probs = {"甲": 0.1, "乙": 0.2, "丙": 0.95}
    monkeypatch.setattr(
        rerank_module, "rerank_scores", lambda query, texts: [probs[t] for t in texts]
    )

    hits = pg_search.hybrid_search_pg("问题", top_k=2)

    # RRF 里丙排在后面，精排把它的相关概率顶到最高，截断发生在精排之后
    assert [hit["id"] for hit in hits] == ["c", "b"]
    assert [hit["rank"] for hit in hits] == [1, 2]
    assert hits[0]["rerank_score"] == 0.95


def test_hybrid_search_pg_rerank_can_be_disabled(monkeypatch) -> None:
    _patch_search(monkeypatch, [_hit("a", "甲", score=0.9), _hit("b", "乙", score=0.8)], [])
    monkeypatch.setattr(
        rerank_module, "rerank_scores", lambda query, texts: [0.1, 0.9]
    )

    assert [hit["id"] for hit in pg_search.hybrid_search_pg("问题", top_k=1, rerank=False)] == ["a"]
    assert [hit["id"] for hit in pg_search.hybrid_search_pg("问题", top_k=1)] == ["b"]
