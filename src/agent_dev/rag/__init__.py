"""RAG 子包：语料加载 → 分块 → 向量化 → 存入 Chroma。"""

from .chunker import Chunk, chunk_text
from .config import ChunkConfig, CollectionConfig
from .loader import Document, iter_documents

__all__ = [
    "Chunk",
    "ChunkConfig",
    "CollectionConfig",
    "Document",
    "chunk_text",
    "iter_documents",
]
