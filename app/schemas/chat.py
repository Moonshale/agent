"""对话相关契约。"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, model_validator


class ChatRequest(BaseModel):
    message: str = Field(default="", description="用户问题；带附件时可为空")
    conversation_id: int | None = Field(default=None, description="为空则新建会话")
    top_k: int | None = Field(default=None, ge=1, le=20, description="检索条数")
    category: str | None = Field(default=None, description="按语料类别过滤")
    attachment_ids: list[int] = Field(
        default_factory=list, max_length=10, description="随本轮上传的附件 id 列表"
    )

    @model_validator(mode="after")
    def _fill_default_message(self) -> "ChatRequest":
        if not self.message.strip():
            if not self.attachment_ids:
                raise ValueError("消息内容不能为空")
            self.message = "请查看并处理我上传的附件。"
        return self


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


class ChatRunOut(BaseModel):
    """后台对话任务状态，供前端切换会话/刷新后恢复展示。"""

    run_id: str
    conversation_id: int
    status: str
    phase: str
    partial_answer: str = ""
    sources: list[dict[str, Any]] | None = None
    pending: PendingConfirm | None = None
    error: str | None = None
    status_text: str | None = None
    last_seq: int = 0


class RunResumeRequest(BaseModel):
    approved: bool = Field(description="是否允许执行被拦下的工具")


class UploadOut(BaseModel):
    id: int
    kind: str
    filename: str
    mime: str
    size: int
    width: int | None = None
    height: int | None = None
    page_count: int | None = None
    has_text: bool = False
    has_page_images: bool = False
    text_preview: str | None = None
