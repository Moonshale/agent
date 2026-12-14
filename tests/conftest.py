"""pytest 公共夹具：用 SQLite 隔离数据库，测试不依赖本地 PostgreSQL。"""

from __future__ import annotations

import os

# 必须在导入 app 之前设置，settings 与 engine 均为惰性创建
os.environ["DATABASE_URL"] = "sqlite+pysqlite:///./qa_agent_test.db"
os.environ.setdefault("DEEPSEEK_API_KEY", "test-key")
os.environ.setdefault("JWT_SECRET", "test-secret")
# 测试里不触发后台记忆抽取，避免真实调用大模型；需要记忆的用例自行打开设置
os.environ["LONG_TERM_MEMORY_ENABLED"] = "false"

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.db.session import get_engine
from app.models import Base


@pytest.fixture
def client() -> Iterator[TestClient]:
    Base.metadata.drop_all(bind=get_engine())
    Base.metadata.create_all(bind=get_engine())

    from app.main import app

    with TestClient(app) as test_client:
        yield test_client

    Base.metadata.drop_all(bind=get_engine())
