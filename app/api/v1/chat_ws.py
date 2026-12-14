"""WebSocket 版流式问答：一次连接处理一个问题。

客户端连上 ``/api/v1/chat/ws`` 后发送一条 JSON：

    {"message": "...", "conversation_id": null, "top_k": null, "category": null}

服务端逐条推送 ``{"event": "start|sources|delta|done|interrupt|error", ...}``，
推送完 ``done`` 后关闭连接；模型请求人工确认时会先推 ``interrupt`` 再关闭，
前端改用 ``POST /api/v1/chat/resume`` 继续。原 POST / GET 接口保持不变。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, WebSocket
from fastapi.concurrency import run_in_threadpool

from app.api.v1.chat import _prepare
from app.db.session import get_session_factory
from app.schemas.chat import ChatRequest
from app.services.chat_stream import iter_events

router = APIRouter()


def _prepare_in_session(payload: ChatRequest) -> tuple[int, str, list[dict[str, str]]]:
    """WebSocket 没有请求级依赖注入，这里自己开一个短会话。"""
    with get_session_factory()() as session:
        return _prepare(payload, session)


@router.websocket("/chat/ws")
async def chat_ws(websocket: WebSocket) -> None:
    await websocket.accept()

    try:
        raw = await websocket.receive_text()
        payload = ChatRequest.model_validate_json(raw)
        conversation_id, title, history = await run_in_threadpool(_prepare_in_session, payload)
    except Exception as exc:
        await websocket.send_json({"event": "error", "message": str(exc)})
        await websocket.close()
        return

    events = iter_events(
        conversation_id=conversation_id,
        title=title,
        message=payload.message,
        history=history,
        top_k=payload.top_k,
        category=payload.category,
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
