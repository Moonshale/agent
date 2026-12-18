"""汇总 v1 所有路由。"""

from fastapi import APIRouter

from app.api.v1 import (
    admin,
    auth,
    chat,
    chat_get,
    chat_runs,
    chat_ws,
    conversations,
    files,
    memories,
    settings,
)

router = APIRouter()
router.include_router(admin.router, tags=["admin"])
router.include_router(auth.router)
router.include_router(chat.router, tags=["chat"])
router.include_router(chat_get.router, tags=["chat"])
router.include_router(chat_runs.router, tags=["chat"])
router.include_router(chat_ws.router, tags=["chat"])
router.include_router(conversations.router, prefix="/conversations", tags=["conversations"])
router.include_router(files.router, prefix="/files", tags=["files"])
router.include_router(memories.router, prefix="/memories", tags=["memories"])
router.include_router(settings.router, tags=["settings"])
