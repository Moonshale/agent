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
from app.db.session import get_engine, init_db
from app.services.agent import init_checkpointer


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """启动时建表、初始化 checkpointer，关闭时释放连接池。

    ``init_db`` / ``dispose`` 是同步阻塞调用，放进线程池执行，避免卡住事件循环。
    """
    await run_in_threadpool(init_db)
    await run_in_threadpool(init_checkpointer)
    try:
        yield
    finally:
        await run_in_threadpool(get_engine().dispose)


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version=__version__,
        debug=settings.debug,
        lifespan=lifespan,
    )
    register_exception_handlers(app)
    # 本地开发前端（Next.js）默认跑在 3000 端口
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(v1_router, prefix="/api/v1")

    @app.get("/health", tags=["health"])
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    return app


app = create_app()
