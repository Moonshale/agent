"""engine / session 工厂。

engine 延迟创建：导入模块不会连接数据库，方便测试与脚本复用。
"""

from __future__ import annotations

from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Engine, create_engine, inspect, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings

# 接入登录时给已有表加的新列；create_all 只建缺失的表，不会 ALTER 老表
_ADDED_COLUMNS: dict[str, dict[str, str]] = {
    "conversations": {"user_id": "VARCHAR(36)"},
    "app_settings": {"user_id": "VARCHAR(36)"},
    "messages": {"attachments": "JSON"},
    "chat_runs": {"status_text": "VARCHAR(200)"},
}


@lru_cache
def get_engine() -> Engine:
    return create_engine(get_settings().database_url, pool_pre_ping=True)


@lru_cache
def get_session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), autoflush=False, expire_on_commit=False)


def get_session() -> Iterator[Session]:
    """FastAPI 依赖：每个请求一个 Session。"""
    with get_session_factory()() as session:
        yield session


def _ensure_columns(engine: Engine) -> None:
    """给已存在的表补列（老数据 user_id 为 NULL，登录后不可见）。"""
    inspector = inspect(engine)
    for table, columns in _ADDED_COLUMNS.items():
        if not inspector.has_table(table):
            continue
        existing = {column["name"] for column in inspector.get_columns(table)}
        for name, ddl_type in columns.items():
            if name in existing:
                continue
            with engine.begin() as conn:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl_type}"))
                # JSON/TEXT 列没有默认 btree 操作符类，PostgreSQL 建索引会报错
                if ddl_type.upper() not in {"JSON", "JSONB", "TEXT"}:
                    conn.execute(
                        text(
                            f"CREATE INDEX IF NOT EXISTS ix_{table}_{name} "
                            f"ON {table} ({name})"
                        )
                    )


def init_db() -> None:
    """开发环境直接建表；正式环境用 alembic 迁移。"""
    from app.models import Base

    engine = get_engine()
    Base.metadata.create_all(bind=engine)
    _ensure_columns(engine)
