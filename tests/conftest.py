"""pytest 公共夹具：用 SQLite 隔离数据库，测试不依赖本地 PostgreSQL。"""

from __future__ import annotations

import os

# 必须在导入 app 之前设置，settings 与 engine 均为惰性创建
os.environ["DATABASE_URL"] = "sqlite+pysqlite:///./qa_agent_test.db"
os.environ.setdefault("DEEPSEEK_API_KEY", "test-key")
os.environ.setdefault("JWT_SECRET", "test-secret")
# 测试里不触发后台记忆抽取，避免真实调用大模型；需要记忆的用例自行打开设置
os.environ["LONG_TERM_MEMORY_ENABLED"] = "false"
# 测试不导出 trace/metric，避免后台导出线程写已关闭的 pytest 捕获流
os.environ["OTEL_EXPORTER"] = "none"
# 测试不连接独立日志库/trace 库，相关用例自行初始化临时 sqlite 库
os.environ["LOG_DB_ENABLED"] = "false"
os.environ["TRACE_DB_ENABLED"] = "false"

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


@pytest.fixture
def auth_headers(client: TestClient) -> dict[str, str]:
    """注册一个测试用户，返回带 Bearer token 的请求头。"""
    response = client.post(
        "/api/v1/auth/register",
        json={"username": "tester", "password": "secret123"},
    )
    assert response.status_code == 201, response.text
    token = response.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}
