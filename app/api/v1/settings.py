"""设置接口：读取/更新会话记忆模式等全局配置。"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import DbSession
from app.schemas.settings import SettingsOut, SettingsUpdate
from app.services.memory import get_app_settings

router = APIRouter()


@router.get("/settings", response_model=SettingsOut)
def read_settings(db: DbSession) -> SettingsOut:
    return SettingsOut.model_validate(get_app_settings(db))


@router.put("/settings", response_model=SettingsOut)
def update_settings(payload: SettingsUpdate, db: DbSession) -> SettingsOut:
    config = get_app_settings(db)
    config.memory_mode = payload.memory_mode
    config.memory_window_messages = payload.memory_window_messages
    config.memory_max_tokens = payload.memory_max_tokens
    db.commit()
    db.refresh(config)
    return SettingsOut.model_validate(config)
