"""对话相关契约。"""

from __future__ import annotations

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


class UploadOut(BaseModel):
    filename: str
    size: int
    text_preview: str | None = None
