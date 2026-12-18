"""FastAPI 应用入口。

启动::

    uvicorn app.main:app --reload
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api.v1.router import router as v1_router
from app.core.config import get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging
from app.core.telemetry import (
    RequestContextMiddleware,
    force_flush_telemetry,
    init_telemetry,
)
from app.db.log_store import init_log_store, shutdown_log_store
from app.db.session import get_engine, init_db
from app.db.trace_store import init_trace_store, shutdown_trace_store
from app.services.agent import init_checkpointer
from app.services.chat_runs import recover_orphan_runs, shutdown_runs


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """启动时建表、初始化 checkpointer、日志库与 trace 库，关闭时释放连接池。

    ``init_db`` / ``dispose`` 是同步阻塞调用，放进线程池执行，避免卡住事件循环。
    """
    settings = get_settings()
    await run_in_threadpool(init_log_store, settings)
    await run_in_threadpool(init_trace_store, settings)
    await run_in_threadpool(init_db)
    await run_in_threadpool(init_checkpointer)
    # 单进程后台线程不跨重启：把上次遗留的 running 任务标为失败，前端可重新提问
    await run_in_threadpool(recover_orphan_runs)
    try:
        yield
    finally:
        await run_in_threadpool(shutdown_runs)
        await run_in_threadpool(get_engine().dispose)
        force_flush_telemetry()
        await run_in_threadpool(shutdown_log_store)
        await run_in_threadpool(shutdown_trace_store)


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(debug=settings.debug)
    app = FastAPI(
        title=settings.app_name,
        version=__version__,
        debug=settings.debug,
        lifespan=lifespan,
    )
    register_exception_handlers(app)
    # 本地开发前端：聊天端 3000 端口，管理台 3001 端口（兼容 localhost/127.0.0.1 任意端口）
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:3000",
            "http://127.0.0.1:3000",
            "http://localhost:3001",
            "http://127.0.0.1:3001",
        ],
        allow_origin_regex=r"https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?",
        allow_methods=["*"],
        allow_headers=["*"],
        # 不缓存预检结果，避免改配置后浏览器仍复用旧的 Access-Control-Allow-Origin
        max_age=0,
    )
    app.add_middleware(RequestContextMiddleware)
    app.include_router(v1_router, prefix="/api/v1")

    @app.get("/health", tags=["health"])
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    # 放在最后注册：OTel 中间件成为最外层，span 覆盖整个请求
    init_telemetry(app, settings)
    return app


app = create_app()
