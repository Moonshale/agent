"""会话相关契约。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.chat import ChatRunOut


class ConversationCreate(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    parent_id: int | None = Field(default=None, description="父会话 id，用于新建子会话")


class ConversationUpdate(BaseModel):
    title: str = Field(min_length=1, max_length=200)


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    role: str
    content: str
    sources: list[dict[str, Any]] | None = None
    attachments: list[dict[str, Any]] | None = None
    created_at: datetime


class ConversationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    parent_id: int | None = None
    created_at: datetime
    updated_at: datetime


class ConversationDetail(ConversationOut):
    messages: list[MessageOut] = []
    # 该会话当前正在生成或等待人工确认的任务；没有则为空
    active_run: ChatRunOut | None = None
