"""最小可跑的 Chroma + sentence-transformers 本地检索示例（完全离线、不依赖任何 API）。

首次运行会下载嵌入模型（约 100 MB），之后走本地缓存。

    python examples/quickstart_chroma.py
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
# 从项目根目录 .env 读取环境变量（HF_ENDPOINT / API key 等都在这里）
load_dotenv(PROJECT_ROOT / ".env")
# 兜底：.env 里没配时也保证能下模型
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")

import chromadb  # noqa: E402
from chromadb.utils import embedding_functions  # noqa: E402

DB_DIR = PROJECT_ROOT / "data" / "chroma"
COLLECTION = "demo"
# 优先用本地已下载的模型目录（离线可用），没有则回落到 HuggingFace 模型 ID
MODEL_DIR = PROJECT_ROOT / "models" / "bge-small-zh-v1.5"
MODEL_NAME = str(MODEL_DIR) if MODEL_DIR.exists() else "BAAI/bge-small-zh-v1.5"

DOCUMENTS = [
    "LangGraph 是 LangChain 的底层图运行时，支持断点续跑和人工介入。",
    "CrewAI 用角色扮演的方式组织多个 agent，适合快速搭原型。",
    "pgvector 让 PostgreSQL 直接支持向量检索，中小规模首选。",
    "Qdrant 用 Rust 编写，过滤性能和易用性比较均衡。",
    "sentence-transformers 可以在本地把文本转成向量，不需要调用 API。",
]

METADATAS = [
    {"topic": "langgraph"},
    {"topic": "crewai"},
    {"topic": "vector-db"},
    {"topic": "vector-db"},
    {"topic": "embedding"},
]


def build() -> chromadb.Collection:
    """创建（或复用）集合，并写入 5 条文档。"""
    client = chromadb.PersistentClient(path=str(DB_DIR))
    embed_fn = embedding_functions.SentenceTransformerEmbeddingFunction(
        model_name=MODEL_NAME,
        device="cpu",
    )
    collection = client.get_or_create_collection(
        name=COLLECTION,
        embedding_function=embed_fn,
        metadata={"hnsw:space": "cosine"},
    )
    # 已写入过就跳过，避免重复 add 报 id 冲突
    if collection.count() == 0:
        collection.add(
            ids=[f"doc{i}" for i in range(len(DOCUMENTS))],
            documents=DOCUMENTS,
            metadatas=METADATAS,
        )
    return collection


def main() -> None:
    collection = build()
    print(f"集合 {COLLECTION} 共 {collection.count()} 条文档，落盘于 {DB_DIR}\n")

    query = "本地怎么把文本变成向量？"
    print(f"查询：{query}\n")

    result = collection.query(query_texts=[query], n_results=3)
    for i, (doc_id, text, distance) in enumerate(
        zip(
            result["ids"][0],
            result["documents"][0],
            result["distances"][0],
            strict=True,
        ),
        start=1,
    ):
        print(f"  {i}. [{doc_id}] 距离={distance:.4f}  {text}")

    print("\n带 metadata 过滤的检索（只看 vector-db 主题）：")
    filtered = collection.query(
        query_texts=[query],
        n_results=2,
        where={"topic": "vector-db"},
    )
    for text in filtered["documents"][0]:
        print(f"  - {text}")


if __name__ == "__main__":
    main()
