"""对话相关契约。"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, description="用户问题")
    conversation_id: int | None = Field(default=None, description="为空则新建会话")
    top_k: int | None = Field(default=None, ge=1, le=20, description="检索条数")
    category: str | None = Field(default=None, description="按语料类别过滤")


class SourceItem(BaseModel):
    rank: int
    title: str
    category: str
    chunk: str
    score: float | None = None
    text: str


class ChatResponse(BaseModel):
    conversation_id: int
    answer: str
    sources: list[SourceItem]


class ResumeRequest(BaseModel):
    """人工确认结果：允许或拒绝被暂停的工具调用。"""

    conversation_id: int = Field(description="被暂停的会话 id")
    approved: bool = Field(description="是否允许执行工具")


class PendingCall(BaseModel):
    """被拦下的工具调用，与 ``interrupt`` 载荷里的结构一致。"""

    id: str
    name: str
    args: dict[str, Any]


class PendingConfirm(BaseModel):
    """仍挂着的人工确认，供刷新页面后回显确认卡片。"""

    action: str
    calls: list[PendingCall]


class UploadOut(BaseModel):
    filename: str
    size: int
    text_preview: str | None = None
