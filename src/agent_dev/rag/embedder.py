"""本地嵌入模型封装（bge-small-zh-v1.5，512 维，CPU 可跑）。"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
from sentence_transformers import SentenceTransformer

from .config import MODEL_NAME, QUERY_INSTRUCTION


class Embedder:
    """把文本编码成归一化向量。

    bge 系列的建议做法：文档侧直接编码，查询侧加指令前缀，
    两边都用 L2 归一化，等价于余弦相似度。
    """

    def __init__(self, model_name: str = MODEL_NAME, *, device: str = "cpu") -> None:
        self.model_name = model_name
        self.model = SentenceTransformer(model_name, device=device)

    @property
    def dimension(self) -> int:
        """向量维度（bge-small-zh 为 512）。"""
        # sentence-transformers 6.x 把方法改名了，这里兼容两代
        getter = getattr(self.model, "get_embedding_dimension", None)
        if getter is None:  # pragma: no cover - 旧版本 ST
            getter = self.model.get_sentence_embedding_dimension
        return int(getter())

    def encode_documents(self, texts: Sequence[str], *, batch_size: int = 32) -> list[list[float]]:
        """批量编码文档块。"""
        if not texts:
            return []
        vectors = self.model.encode(
            list(texts),
            batch_size=batch_size,
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        return np.asarray(vectors, dtype=np.float32).tolist()

    def encode_query(self, query: str) -> list[float]:
        """编码一条查询（自动加检索指令）。"""
        vector = self.model.encode(
            [QUERY_INSTRUCTION + query],
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        return np.asarray(vector, dtype=np.float32)[0].tolist()
