"""SSE 事件流的公共实现，供 POST /chat/stream 与 GET /chat/stream 共用。"""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

from app.db.session import get_session_factory
from app.models.conversation import Conversation
from app.models.message import Message
from app.services.agent import format_sources, stream_answer

STREAM_HEADERS = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


def sse(event: str, data: dict[str, Any]) -> str:
    """拼一条 SSE 事件（data 为 JSON，含中文不转义）。"""
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def iter_events(
    *,
    conversation_id: int,
    title: str,
    message: str,
    history: list[dict[str, str]],
    top_k: int | None,
    category: str | None,
) -> Iterator[tuple[str, dict[str, Any]]]:
    """产出 ``(事件名, 数据)``，供 SSE 与 WebSocket 两种传输复用。"""
    yield "start", {"conversation_id": conversation_id, "title": title}

    parts: list[str] = []
    sources: list[dict[str, Any]] = []
    sent_sources = False
    try:
        for partial, hits in stream_answer(
            message, history=history, top_k=top_k, category=category
        ):
            if not sent_sources:
                sources = format_sources(hits)
                yield "sources", {"sources": sources}
                sent_sources = True

            delta = partial[len("".join(parts)) :] if partial else ""
            if delta:
                parts.append(delta)
                yield "delta", {"text": delta}
    except Exception as exc:
        yield "error", {"message": str(exc)}
        return

    answer = "".join(parts)
    # 流式响应期间依赖注入的 Session 可能已关闭，这里单独开一个会话落库
    with get_session_factory()() as session:
        session.add(
            Message(
                conversation_id=conversation_id,
                role="assistant",
                content=answer,
                sources=sources or None,
            )
        )
        conversation = session.get(Conversation, conversation_id)
        if conversation is not None:
            conversation.updated_at = datetime.now(UTC)
        session.commit()

    yield "done", {"conversation_id": conversation_id, "sources": sources}


def stream_events(
    *,
    conversation_id: int,
    title: str,
    message: str,
    history: list[dict[str, str]],
    top_k: int | None,
    category: str | None,
) -> Iterator[str]:
    """把事件序列编码成 SSE 文本帧（POST / GET 共用）。"""
    for event, data in iter_events(
        conversation_id=conversation_id,
        title=title,
        message=message,
        history=history,
        top_k=top_k,
        category=category,
    ):
        yield sse(event, data)
