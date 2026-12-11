"""pgvector 存储层：建表、批量写入、向量检索、分页读取。

表结构放在 ``qa_agent`` 库的 ``rag_chunks``：一行一个分块，向量列用
``vector(512)``（bge-small-zh-v1.5 的维度），并建 HNSW 余弦索引。

这里刻意用原生 SQL 而不是 ORM：``pgvector`` 的类型在 SQLite 测试库中
不存在，走 ORM 会让 ``Base.metadata.create_all`` 在测试里失败。
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Engine

from app.db.session import get_engine

TABLE = "rag_chunks"
DEFAULT_COLLECTION = "rag_corpus"

_INSERT_SQL = text(
    f"""
    INSERT INTO {TABLE} (
        collection, id, doc_id, title, category, source, license,
        chunk_index, chunk_total, start_char, chars, text, embedding
    ) VALUES (
        :collection, :id, :doc_id, :title, :category, :source, :license,
        :chunk_index, :chunk_total, :start_char, :chars, :text,
        CAST(:embedding AS vector)
    )
    ON CONFLICT (collection, id) DO UPDATE SET
        doc_id = EXCLUDED.doc_id,
        title = EXCLUDED.title,
        category = EXCLUDED.category,
        source = EXCLUDED.source,
        license = EXCLUDED.license,
        chunk_index = EXCLUDED.chunk_index,
        chunk_total = EXCLUDED.chunk_total,
        start_char = EXCLUDED.start_char,
        chars = EXCLUDED.chars,
        text = EXCLUDED.text,
        embedding = EXCLUDED.embedding,
        updated_at = now()
    """
)


def vector_literal(values: Sequence[float]) -> str:
    """把向量转成 pgvector 文本格式 ``[0.1,0.2,...]``。

    用 ``repr`` 保证浮点往返精度；索引与查询必须用同一种距离（余弦）。
    """
    return "[" + ",".join(repr(float(v)) for v in values) + "]"


def ensure_schema(engine: Engine | None = None, *, dimension: int = 512) -> None:
    """创建扩展、表和索引；已存在时只校验维度。"""
    engine = engine or get_engine()
    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        conn.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS {TABLE} (
                    collection   text        NOT NULL DEFAULT '{DEFAULT_COLLECTION}',
                    id           text        NOT NULL,
                    doc_id       text        NOT NULL,
                    title        text        NOT NULL DEFAULT '',
                    category     text        NOT NULL DEFAULT '',
                    source       text        NOT NULL DEFAULT '',
                    license      text        NOT NULL DEFAULT '',
                    chunk_index  integer     NOT NULL DEFAULT 0,
                    chunk_total  integer     NOT NULL DEFAULT 0,
                    start_char   integer     NOT NULL DEFAULT 0,
                    chars        integer     NOT NULL DEFAULT 0,
                    text         text        NOT NULL,
                    embedding    vector({int(dimension)}) NOT NULL,
                    created_at   timestamptz NOT NULL DEFAULT now(),
                    updated_at   timestamptz NOT NULL DEFAULT now(),
                    PRIMARY KEY (collection, id)
                )
                """
            )
        )

        current = conn.execute(
            text(
                "SELECT format_type(atttypid, atttypmod) FROM pg_attribute "
                "WHERE attrelid = CAST(:table AS regclass) AND attname = 'embedding'"
            ),
            {"table": TABLE},
        ).scalar_one()
        expected = f"vector({int(dimension)})"
        if current != expected:
            raise RuntimeError(
                f"{TABLE}.embedding 维度是 {current}，当前模型输出 {expected}；"
                "换模型后请先 DROP TABLE 再重新入库"
            )

        conn.execute(
            text(
                f"CREATE INDEX IF NOT EXISTS ix_{TABLE}_category "
                f"ON {TABLE} (collection, category)"
            )
        )
        conn.execute(
            text(
                f"CREATE INDEX IF NOT EXISTS ix_{TABLE}_embedding "
                f"ON {TABLE} USING hnsw (embedding vector_cosine_ops)"
            )
        )


def upsert_chunks(rows: Sequence[dict[str, Any]], *, engine: Engine | None = None) -> int:
    """批量 upsert；``(collection, id)`` 冲突时覆盖，重复执行不产生脏数据。"""
    if not rows:
        return 0
    engine = engine or get_engine()
    with engine.begin() as conn:
        conn.execute(_INSERT_SQL, list(rows))
    return len(rows)


def search(
    embedding: Sequence[float],
    *,
    top_k: int = 5,
    category: str | None = None,
    collection: str = DEFAULT_COLLECTION,
    engine: Engine | None = None,
) -> list[dict[str, Any]]:
    """按余弦距离检索，返回结构与 Chroma 版 ``_vector_hits`` 对齐。"""
    engine = engine or get_engine()
    sql = f"""
        SELECT id, title, category, chunk_index, chunk_total, text,
               embedding <=> CAST(:query AS vector) AS distance
        FROM {TABLE}
        WHERE collection = :collection
    """
    params: dict[str, Any] = {
        "query": vector_literal(embedding),
        "collection": collection,
        "top_k": top_k,
    }
    if category:
        sql += " AND category = :category"
        params["category"] = category
    sql += " ORDER BY embedding <=> CAST(:query AS vector) LIMIT :top_k"

    with engine.connect() as conn:
        rows = conn.execute(text(sql), params).mappings().all()

    hits: list[dict[str, Any]] = []
    for row in rows:
        distance = float(row["distance"])
        score = 1.0 - distance
        hits.append(
            {
                "id": row["id"],
                "score": score,
                "vector_score": score,
                "bm25_score": None,
                "distance": distance,
                "title": row["title"],
                "category": row["category"],
                "chunk": f"{row['chunk_index'] + 1}/{row['chunk_total']}",
                "text": row["text"],
                "source": "pgvector",
            }
        )
    return hits


def count_chunks(collection: str = DEFAULT_COLLECTION, *, engine: Engine | None = None) -> int:
    """集合内分块数量。"""
    engine = engine or get_engine()
    with engine.connect() as conn:
        return int(
            conn.execute(
                text(f"SELECT count(*) FROM {TABLE} WHERE collection = :collection"),
                {"collection": collection},
            ).scalar_one()
        )


def reset_collection(
    collection: str = DEFAULT_COLLECTION,
    *,
    category: str | None = None,
    engine: Engine | None = None,
) -> int:
    """删除某个集合（可选只删某个类别）的全部块，返回删除条数。"""
    engine = engine or get_engine()
    sql = f"DELETE FROM {TABLE} WHERE collection = :collection"
    params: dict[str, Any] = {"collection": collection}
    if category:
        sql += " AND category = :category"
        params["category"] = category
    with engine.begin() as conn:
        result = conn.execute(text(sql), params)
    return int(result.rowcount or 0)


def fetch_page(
    collection: str = DEFAULT_COLLECTION,
    *,
    limit: int = 2000,
    offset: int = 0,
    engine: Engine | None = None,
) -> dict[str, list[Any]]:
    """分页读取块（不含向量），供 BM25 建索引使用。"""
    engine = engine or get_engine()
    with engine.connect() as conn:
        rows = (
            conn.execute(
                text(
                    f"""
                    SELECT id, text, title, category, doc_id, chunk_index, chunk_total
                    FROM {TABLE}
                    WHERE collection = :collection
                    ORDER BY id
                    LIMIT :limit OFFSET :offset
                    """
                ),
                {"collection": collection, "limit": limit, "offset": offset},
            )
            .mappings()
            .all()
        )

    return {
        "ids": [row["id"] for row in rows],
        "documents": [row["text"] for row in rows],
        "metadatas": [
            {
                "doc_id": row["doc_id"],
                "title": row["title"],
                "category": row["category"],
                "chunk_index": row["chunk_index"],
                "chunk_total": row["chunk_total"],
            }
            for row in rows
        ],
    }


class PgCollection:
    """模拟 Chroma ``Collection`` 的 ``count()`` / ``get()``。

    这样 :func:`app.services.rag.bm25_store.load_index` 可以原样复用，
    不用为 PG 再写一份 BM25 索引与缓存逻辑。
    """

    def __init__(self, name: str = DEFAULT_COLLECTION) -> None:
        self.name = name

    def count(self) -> int:
        return count_chunks(self.name)

    def get(
        self,
        *,
        limit: int = 2000,
        offset: int = 0,
        include: list[str] | None = None,  # 与 Chroma 签名兼容，PG 总是全返回
    ) -> dict[str, list[Any]]:
        return fetch_page(self.name, limit=limit, offset=offset)
