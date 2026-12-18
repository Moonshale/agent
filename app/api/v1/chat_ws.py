"""WebSocket 版流式问答：一次连接处理一个问题。

客户端连上 ``/api/v1/chat/ws?token=<jwt>`` 后发送一条 JSON：

    {"message": "...", "conversation_id": null, "top_k": null, "category": null}

服务端逐条推送 ``{"event": "start|sources|delta|done|interrupt|error", ...}``，
推送完 ``done`` 后关闭连接；模型请求人工确认时会先推 ``interrupt`` 再关闭，
前端改用 ``POST /api/v1/chat/resume`` 继续。原 POST / GET 接口保持不变。
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, WebSocket
from fastapi.concurrency import run_in_threadpool

from app.api.deps import resolve_user
from app.api.v1.chat import _prepare
from app.core.exceptions import user_facing_message
from app.db.session import get_session_factory
from app.schemas.chat import ChatRequest
from app.services.chat_stream import iter_events

router = APIRouter()
logger = logging.getLogger(__name__)


def _prepare_in_session(
    payload: ChatRequest, token: str | None
) -> tuple[int, str, list[dict[str, Any]], list[dict[str, Any]], str]:
    """WebSocket 没有请求级依赖注入，这里自己开一个短会话并校验 token。"""
    with get_session_factory()() as session:
        user = resolve_user(session, token)
        conversation_id, title, history, attachments = _prepare(payload, session, user.id)
        return conversation_id, title, history, attachments, user.id


@router.websocket("/chat/ws")
async def chat_ws(websocket: WebSocket) -> None:
    await websocket.accept()
    token = websocket.query_params.get("token")

    try:
        raw = await websocket.receive_text()
        payload = ChatRequest.model_validate_json(raw)
    except Exception:
        await websocket.send_json({"event": "error", "message": "请求参数有误，请检查后重试"})
        await websocket.close()
        return

    try:
        conversation_id, title, history, attachments, user_id = await run_in_threadpool(
            _prepare_in_session, payload, token
        )
    except Exception as exc:
        logger.warning(
            "chat ws request failed",
            extra={"extra_fields": {"error_type": type(exc).__name__}},
        )
        await websocket.send_json({"event": "error", "message": user_facing_message(exc)})
        await websocket.close()
        return

    events = iter_events(
        conversation_id=conversation_id,
        title=title,
        message=payload.message,
        history=history,
        top_k=payload.top_k,
        category=payload.category,
        user_id=user_id,
        attachments=attachments,
    )

    def next_event() -> tuple[str, dict[str, Any]] | None:
        # 用哨兵值代替 StopIteration，避免它穿过线程池进入协程
        return next(events, None)

    try:
        while True:
            item = await run_in_threadpool(next_event)
            if item is None:
                break
            event, data = item
            await websocket.send_json({"event": event, **data})
    except Exception:
        # 客户端提前断开（或发送失败）时直接结束，不落助手消息
        return
    finally:
        events.close()

    await websocket.close()
