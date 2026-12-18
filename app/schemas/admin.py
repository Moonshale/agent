"""管理台接口契约：用户列表、trace 列表与调用链详情。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class AdminUserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    username: str
    phone: str | None = None
    is_active: bool
    created_at: datetime


class AdminUserListOut(BaseModel):
    items: list[AdminUserOut]
    total: int
    page: int
    page_size: int


class TraceListItemOut(BaseModel):
    trace_id: str
    query: str
    answer: str
    info_type: str
    request_time: datetime
    user_id: str | None = None
    outcome: str | None = None
    duration_ms: float | None = None
    # 从 span 聚合出的整轮摘要：token、模型、工具、重试与失败根因
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    models: list[str] = Field(default_factory=list)
    tools: list[str] = Field(default_factory=list)
    retry_count: int = 0
    error_summary: str | None = None


class TraceListOut(BaseModel):
    items: list[TraceListItemOut]
    total: int
    page: int
    page_size: int


class TraceSpanOut(BaseModel):
    span_id: str
    parent_span_id: str | None = None
    name: str
    kind: str
    start_time: datetime
    end_time: datetime
    duration_ms: float
    attributes: dict[str, Any] = Field(default_factory=dict)
    input: str = ""
    output: str = ""
    raw_output: str = ""
    status_code: str = "UNSET"
    status_message: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0


class TraceDetailOut(TraceListItemOut):
    spans: list[TraceSpanOut] = Field(default_factory=list)
