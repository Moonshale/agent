"""GET 版流式问答，供 EventSource（只能发 GET、不能带请求头）使用。

登录凭证通过查询参数 ``token`` 传入，其余事件序列与 ``POST /chat/stream`` 完全一致，
原 POST 接口保持不变。
"""

from __future__ import annotations

from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse
from opentelemetry import trace

from app.api.deps import DbSession, resolve_user
from app.api.v1.chat import _prepare
from app.core.exceptions import BadRequestError
from app.schemas.chat import ChatRequest
from app.services.chat_stream import STREAM_HEADERS, stream_events

router = APIRouter()


@router.get("/chat/stream")
def chat_stream_get(
    db: DbSession,
    token: str | None = Query(default=None, description="登录 token（EventSource 不能带请求头）"),
    message: str = Query(min_length=1, description="用户问题"),
    conversation_id: int | None = Query(default=None, description="为空则新建会话"),
    top_k: int | None = Query(default=None, ge=1, le=20, description="检索条数"),
    category: str | None = Query(default=None, description="按语料类别过滤"),
    attachment_ids: str | None = Query(
        default=None, description="逗号分隔的附件 id 列表"
    ),
) -> StreamingResponse:
    """用查询参数发起流式问答，浏览器可直接用 ``EventSource`` 消费。"""
    user = resolve_user(db, token)
    parsed_ids: list[int] = []
    if attachment_ids:
        try:
            parsed_ids = [int(item) for item in attachment_ids.split(",") if item.strip()]
        except ValueError as exc:
            raise BadRequestError("attachment_ids 格式有误") from exc
    payload = ChatRequest(
        message=message,
        conversation_id=conversation_id,
        top_k=top_k,
        category=category,
        attachment_ids=parsed_ids,
    )
    conversation_id_value, title, history, attachments = _prepare(payload, db, user.id)

    return StreamingResponse(
        stream_events(
            conversation_id=conversation_id_value,
            title=title,
            message=payload.message,
            history=history,
            top_k=payload.top_k,
            category=payload.category,
            user_id=user.id,
            attachments=attachments,
            request_span=trace.get_current_span(),
        ),
        media_type="text/event-stream",
        headers=STREAM_HEADERS,
    )
