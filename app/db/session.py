"""engine / session 工厂。

engine 延迟创建：导入模块不会连接数据库，方便测试与脚本复用。
"""

from __future__ import annotations

from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings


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


def init_db() -> None:
    """开发环境直接建表；正式环境用 alembic 迁移。"""
    from app.models import Base

    Base.metadata.create_all(bind=get_engine())
