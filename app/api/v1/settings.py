"""设置接口：按当前登录用户读取/更新会话记忆模式等配置。"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import CurrentUser, DbSession
from app.schemas.settings import SettingsOut, SettingsUpdate
from app.services.memory import get_app_settings

router = APIRouter()


@router.get("/settings", response_model=SettingsOut)
def read_settings(db: DbSession, user: CurrentUser) -> SettingsOut:
    return SettingsOut.model_validate(get_app_settings(db, user.id))


@router.put("/settings", response_model=SettingsOut)
def update_settings(
    payload: SettingsUpdate, db: DbSession, user: CurrentUser
) -> SettingsOut:
    config = get_app_settings(db, user.id)
    config.memory_mode = payload.memory_mode
    config.memory_window_messages = payload.memory_window_messages
    config.memory_max_tokens = payload.memory_max_tokens
    config.long_term_memory_enabled = payload.long_term_memory_enabled
    config.memory_recall_top_k = payload.memory_recall_top_k
    config.memory_min_score = payload.memory_min_score
    db.commit()
    db.refresh(config)
    return SettingsOut.model_validate(config)
