"""SSE 事件流的公共实现，供 POST /chat/stream、GET /chat/stream 与 /chat/resume 共用。

一轮完整对话的事件序列::

    start → sources → delta… → done
                       └─ 需要人工确认时：sources → interrupt（本轮流结束）
    resume（允许/拒绝）→ sources → delta… → done（或再次 interrupt）
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

from app.db.session import get_session_factory
from app.models.conversation import Conversation
from app.models.message import Message
from app.services.agent import checkpointer_available, format_sources, resume_answer, stream_answer
from app.services.long_term_memory import schedule_extraction

STREAM_HEADERS = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


def sse(event: str, data: dict[str, Any]) -> str:
    """拼一条 SSE 事件（data 为 JSON，含中文不转义）。"""
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def thread_id_for(conversation_id: int) -> str:
    """会话与检查点线程一一对应：前端只认 conversation_id，线程 id 由后端推导。"""
    return f"conv-{conversation_id}"


def _save_assistant(conversation_id: int, answer: str, sources: list[dict[str, Any]]) -> None:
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


def _iter_frames(
    frames: Iterator[tuple[str, list[dict[str, Any]]]],
    *,
    conversation_id: int,
    interrupts: list[dict[str, Any]],
    user_message: str = "",
) -> Iterator[tuple[str, dict[str, Any]]]:
    """把 ``(累计答案, 来源)`` 序列转成事件，并在结束时落库。"""
    parts: list[str] = []
    sources: list[dict[str, Any]] = []
    sent_sources = False

    try:
        for partial, hits in frames:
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

    if interrupts:
        # 图在工具执行前暂停：本轮不落库，等 resume 产出答案后再写
        payload = interrupts[0]
        yield (
            "interrupt",
            {
                "action": payload.get("action", "tool_confirm"),
                "calls": payload.get("calls") or [],
            },
        )
        return

    answer = "".join(parts)
    _save_assistant(conversation_id, answer, sources)
    # 落库后再异步抽取长期记忆；user_message 为空时后台会自己查最近一条用户消息
    schedule_extraction(conversation_id, user_message, answer)
    yield "done", {"conversation_id": conversation_id, "sources": sources}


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

    interrupts: list[dict[str, Any]] = []
    frames = stream_answer(
        message,
        history=history,
        top_k=top_k,
        category=category,
        # 没有 Postgres 就没有检查点，退化成「问完即走」的普通图
        thread_id=thread_id_for(conversation_id) if checkpointer_available() else None,
        on_interrupt=interrupts.append,
    )
    yield from _iter_frames(
        frames,
        conversation_id=conversation_id,
        interrupts=interrupts,
        user_message=message,
    )


def iter_resume_events(
    *, conversation_id: int, approved: bool
) -> Iterator[tuple[str, dict[str, Any]]]:
    """人工确认后继续同一条线程，事件序列与首轮一致。"""
    interrupts: list[dict[str, Any]] = []
    frames = resume_answer(
        thread_id=thread_id_for(conversation_id),
        approved=approved,
        on_interrupt=interrupts.append,
    )
    yield from _iter_frames(frames, conversation_id=conversation_id, interrupts=interrupts)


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


def stream_resume_events(*, conversation_id: int, approved: bool) -> Iterator[str]:
    """把确认后的续跑事件编码成 SSE 文本帧。"""
    for event, data in iter_resume_events(conversation_id=conversation_id, approved=approved):
        yield sse(event, data)
