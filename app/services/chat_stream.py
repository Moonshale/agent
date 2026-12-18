"""SSE 事件流的公共实现，供 POST /chat/stream、GET /chat/stream 与 /chat/resume 共用。

一轮完整对话的事件序列::

    start → sources → delta… → done
                       └─ 需要人工确认时：sources → interrupt（本轮流结束）
    resume（允许/拒绝）→ sources → delta… → done（或再次 interrupt）
    工具执行/整理结果期间会插入 status 事件，告诉前端后台仍在工作。
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any

from opentelemetry import trace
from opentelemetry.context import Context
from opentelemetry.trace import Span
from sqlalchemy import select

from app.core.exceptions import user_facing_message
from app.core.logging import user_id_var
from app.core.telemetry import (
    get_meter,
    get_tracer,
    inject_trace_context,
    record_span_error,
    set_span_io,
    trace_context_from_carrier,
)
from app.db.session import get_session_factory
from app.db.trace_store import record_trace_turn
from app.models.conversation import Conversation
from app.models.message import Message
from app.services.agent import (
    StatusFrame,
    checkpointer_available,
    format_sources,
    get_turn_trace_context,
    resume_answer,
    stream_answer,
)
from app.services.long_term_memory import schedule_extraction

logger = logging.getLogger(__name__)
tracer = get_tracer(__name__)

STREAM_HEADERS = {
    # no-transform 让 Next 代理等中间层跳过 gzip，避免 SSE 被压缩缓冲
    "Cache-Control": "no-cache, no-transform",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


@lru_cache(maxsize=1)
def _instruments() -> tuple[Any, Any]:
    meter = get_meter(__name__)
    return (
        meter.create_counter("chat.turns", unit="1", description="对话轮次"),
        meter.create_histogram("chat.turn.duration", unit="s", description="单轮对话耗时"),
    )


def _format_turn_input(
    *,
    conversation_id: int,
    message: str = "",
    top_k: int | None = None,
    category: str | None = None,
    attachments: list[dict[str, Any]] | None = None,
    approved: bool | None = None,
) -> str:
    """拼出请求节点的入参摘要，避免把长文本附件内容整段塞进 span。"""
    lines: list[str] = []
    if message:
        lines.append(f"问题：{message}")
    if approved is not None:
        lines.append(f"人工确认：{'允许' if approved else '拒绝'}")
    params = [f"conversation_id={conversation_id}"]
    if top_k is not None:
        params.append(f"top_k={top_k}")
    if category:
        params.append(f"category={category}")
    if attachments:
        names = "、".join(
            f"{item.get('filename') or item.get('id')}({item.get('kind', 'file')})"
            for item in attachments
        )
        params.append(f"attachments=[{names}]")
    lines.append("参数：" + ", ".join(params))
    return "\n".join(lines)


def _set_turn_io(
    span: Span,
    request_span: Span | None,
    *,
    input_text: str | None = None,
    output_text: str | None = None,
) -> None:
    """同时给 ``chat.turn`` 与 HTTP 请求根节点记录输入/输出。"""
    targets = (span,) if request_span is None else (span, request_span)
    for target in targets:
        if target.is_recording():
            set_span_io(target, input_text=input_text, output_text=output_text)


def _iter_in_turn_scope(
    events: Iterator[tuple[str, dict[str, Any]]],
    *,
    span: Span,
    user_id: str,
) -> Iterator[tuple[str, dict[str, Any]]]:
    """逐次推进事件生成器，并在同一次同步调用内绑定 span 与 user_id。

    Starlette 会把同步生成器的每次 ``next()`` 放到线程池的不同 Context 副本里执行；
    若跨 yield 持有 ContextVar Token，收尾时 reset 会抛
    ``ValueError: Token was created in a different Context``。这里每次推进都重新
    进入 span/user_id 作用域并在同一个 ``next()`` 内还原。
    """
    try:
        while True:
            user_token = user_id_var.set(user_id)
            span_scope = trace.use_span(
                span,
                end_on_exit=False,
                record_exception=False,
                set_status_on_exception=False,
            )
            span_scope.__enter__()
            finished = False
            try:
                try:
                    item = next(events)
                except StopIteration:
                    finished = True
                    item = None
            finally:
                span_scope.__exit__(None, None, None)
                user_id_var.reset(user_token)
            if finished:
                return
            yield item
    finally:
        events.close()


def _chat_turn_events(
    build: Callable[[Span], Iterator[tuple[str, dict[str, Any]]]],
    *,
    conversation_id: int,
    user_id: str,
    phase: str,
    top_k: int | None = None,
    category: str | None = None,
    approved: bool | None = None,
    parent_context: Context | None = None,
    input_text: str | None = None,
    request_span: Span | None = None,
) -> Iterator[tuple[str, dict[str, Any]]]:
    """包住整轮 SSE 流，把用户上下文、耗时与子 span 收敛到同一个 ``chat.turn``。"""
    counter, duration = _instruments()
    span = (
        tracer.start_span("chat.turn")
        if parent_context is None
        else tracer.start_span("chat.turn", context=parent_context)
    )
    span.set_attribute("chat.phase", phase)
    span.set_attribute("chat.conversation_id", conversation_id)
    span.set_attribute("enduser.id", user_id)
    if top_k is not None:
        span.set_attribute("chat.top_k", top_k)
    if category:
        span.set_attribute("chat.category", category)
    if approved is not None:
        span.set_attribute("chat.approved", approved)
    if input_text is not None:
        _set_turn_io(span, request_span, input_text=input_text)
    started = time.perf_counter()
    try:
        yield from _iter_in_turn_scope(build(span), span=span, user_id=user_id)
    finally:
        span.end()
        attributes = {"phase": phase}
        counter.add(1, attributes)
        duration.record(time.perf_counter() - started, attributes)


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


def _latest_user_message(conversation_id: int) -> str:
    try:
        with get_session_factory()() as session:
            stmt = (
                select(Message.content)
                .where(Message.conversation_id == conversation_id, Message.role == "user")
                .order_by(Message.id.desc())
                .limit(1)
            )
            return session.scalar(stmt) or ""
    except Exception:
        return ""


def _resolve_info_type(category: str | None, sources: list[dict[str, Any]]) -> str:
    if category:
        return category
    for source in sources:
        label = str(source.get("category") or "").strip()
        if label:
            return label
    return "通用问答"


def _record_turn_trace(
    span: Span,
    *,
    conversation_id: int,
    user_message: str,
    answer: str,
    sources: list[dict[str, Any]],
    category: str | None,
    user_id: str,
    outcome: str,
    turn_started_ns: int | None = None,
) -> None:
    ctx = span.get_span_context()
    if not ctx or not ctx.is_valid:
        return
    query = user_message.strip() or _latest_user_message(conversation_id)
    started_ns = turn_started_ns or getattr(span, "start_time", None)
    request_time = (
        datetime.fromtimestamp(started_ns / 1_000_000_000, UTC)
        if isinstance(started_ns, int) and started_ns > 0
        else datetime.now(UTC)
    )
    duration_ms = max((datetime.now(UTC) - request_time).total_seconds() * 1000, 0.0)
    record_trace_turn(
        trace_id=f"{ctx.trace_id:032x}",
        query=query,
        answer=answer,
        info_type=_resolve_info_type(category, sources),
        request_time=request_time,
        user_id=user_id,
        outcome=outcome,
        duration_ms=round(duration_ms, 3),
    )


def _iter_frames(
    frames: Iterator[tuple[str, list[dict[str, Any]]] | StatusFrame],
    *,
    conversation_id: int,
    interrupts: list[dict[str, Any]],
    user_message: str = "",
    user_id: str,
    category: str | None = None,
    turn_started_ns: int | None = None,
    request_span: Span | None = None,
) -> Iterator[tuple[str, dict[str, Any]]]:
    """把 ``(累计答案, 来源)`` 序列转成事件，并在结束时落库。"""
    parts: list[str] = []
    sources: list[dict[str, Any]] = []
    sent_sources = False
    span = trace.get_current_span()

    try:
        for frame in frames:
            if isinstance(frame, StatusFrame):
                yield "status", {"text": frame.text}
                continue

            partial, hits = frame
            if not sent_sources:
                sources = format_sources(hits)
                span.set_attribute("chat.sources", len(sources))
                yield "sources", {"sources": sources}
                sent_sources = True

            delta = partial[len("".join(parts)) :] if partial else ""
            if delta:
                parts.append(delta)
                yield "delta", {"text": delta}
    except Exception as exc:
        record_span_error(span, exc)
        span.set_attribute("chat.outcome", "error")
        span.set_attribute("chat.error_type", type(exc).__name__)
        _set_turn_io(
            span,
            request_span,
            output_text=(
                f"生成失败：{user_facing_message(exc)}"
                f"（{type(exc).__name__}: {exc}）"
            ),
        )
        logger.warning(
            "chat turn failed",
            extra={
                "extra_fields": {
                    "conversation_id": conversation_id,
                    "outcome": "error",
                    "error_type": type(exc).__name__,
                }
            },
        )
        _record_turn_trace(
            span,
            conversation_id=conversation_id,
            user_message=user_message,
            answer="",
            sources=sources,
            category=category,
            user_id=user_id,
            outcome="error",
            turn_started_ns=turn_started_ns,
        )
        yield "error", {"message": user_facing_message(exc)}
        return

    if interrupts:
        # 图在工具执行前暂停：本轮不落日志/记录，等 resume 产出最终答案后统一写一条
        payload = interrupts[0]
        span.set_attribute("chat.outcome", "interrupted")
        span.set_attribute("chat.interrupted", True)
        calls = payload.get("calls") or []
        call_lines = [
            f"- {call.get('name')}({json.dumps(call.get('args') or {}, ensure_ascii=False)})"
            for call in calls
        ]
        _set_turn_io(
            span,
            request_span,
            output_text="等待人工确认：" + ("\n" + "\n".join(call_lines) if call_lines else ""),
        )
        logger.debug(
            "chat turn interrupted",
            extra={
                "extra_fields": {
                    "conversation_id": conversation_id,
                    "outcome": "interrupted",
                    "calls": len(payload.get("calls") or []),
                }
            },
        )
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
    schedule_extraction(conversation_id, user_message, answer, user_id=user_id)
    span.set_attribute("chat.outcome", "done")
    span.set_attribute("chat.interrupted", False)
    span.set_attribute("chat.answer_chars", len(answer))
    _set_turn_io(span, request_span, output_text=answer)
    _record_turn_trace(
        span,
        conversation_id=conversation_id,
        user_message=user_message,
        answer=answer,
        sources=sources,
        category=category,
        user_id=user_id,
        outcome="done",
        turn_started_ns=turn_started_ns,
    )
    logger.info(
        "chat turn finished",
        extra={
            "extra_fields": {
                "conversation_id": conversation_id,
                "outcome": "done",
                "answer_chars": len(answer),
                "sources": len(sources),
            }
        },
    )
    yield "done", {"conversation_id": conversation_id, "sources": sources}


def iter_events(
    *,
    conversation_id: int,
    title: str,
    message: str,
    history: list[dict[str, Any]],
    top_k: int | None,
    category: str | None,
    user_id: str,
    attachments: list[dict[str, Any]] | None = None,
    request_span: Span | None = None,
) -> Iterator[tuple[str, dict[str, Any]]]:
    """产出 ``(事件名, 数据)``，供 SSE 与 WebSocket 两种传输复用。"""

    def build(span: Span) -> Iterator[tuple[str, dict[str, Any]]]:
        yield "start", {"conversation_id": conversation_id, "title": title}

        # 本轮 trace 上下文与起始时间随检查点保存，人工确认后 resume 复用同一条 trace
        carrier = inject_trace_context()
        started_ns = (
            span.start_time if isinstance(getattr(span, "start_time", None), int) else None
        )

        interrupts: list[dict[str, Any]] = []
        frames = stream_answer(
            message,
            history=history,
            top_k=top_k,
            category=category,
            attachments=attachments,
            # 没有 Postgres 就没有检查点，退化成「问完即走」的普通图
            thread_id=thread_id_for(conversation_id) if checkpointer_available() else None,
            on_interrupt=interrupts.append,
            trace_context=carrier,
            turn_started_ns=started_ns,
            emit_status=True,
        )
        yield from _iter_frames(
            frames,
            conversation_id=conversation_id,
            interrupts=interrupts,
            user_message=message,
            user_id=user_id,
            category=category,
            turn_started_ns=started_ns,
            request_span=request_span,
        )

    yield from _chat_turn_events(
        build,
        conversation_id=conversation_id,
        user_id=user_id,
        phase="initial",
        top_k=top_k,
        category=category,
        input_text=_format_turn_input(
            conversation_id=conversation_id,
            message=message,
            top_k=top_k,
            category=category,
            attachments=attachments,
        ),
        request_span=request_span,
    )


def iter_resume_events(
    *,
    conversation_id: int,
    approved: bool,
    user_id: str,
    request_span: Span | None = None,
) -> Iterator[tuple[str, dict[str, Any]]]:
    """人工确认后继续同一条线程，事件序列与首轮一致。"""
    thread_id = thread_id_for(conversation_id)
    turn = get_turn_trace_context(thread_id)
    carrier = turn.get("carrier") if turn else None
    started_ns = turn.get("started_ns") if turn else None
    category = turn.get("category") if turn else None

    def build(span: Span) -> Iterator[tuple[str, dict[str, Any]]]:
        interrupts: list[dict[str, Any]] = []
        frames = resume_answer(
            thread_id=thread_id,
            approved=approved,
            on_interrupt=interrupts.append,
            emit_status=True,
        )
        yield from _iter_frames(
            frames,
            conversation_id=conversation_id,
            interrupts=interrupts,
            user_id=user_id,
            category=category,
            turn_started_ns=started_ns,
            request_span=request_span,
        )

    yield from _chat_turn_events(
        build,
        conversation_id=conversation_id,
        user_id=user_id,
        phase="resume",
        approved=approved,
        category=category,
        parent_context=trace_context_from_carrier(carrier),
        input_text=_format_turn_input(
            conversation_id=conversation_id,
            message=_latest_user_message(conversation_id),
            category=category,
            approved=approved,
        ),
        request_span=request_span,
    )


def stream_events(
    *,
    conversation_id: int,
    title: str,
    message: str,
    history: list[dict[str, Any]],
    top_k: int | None,
    category: str | None,
    user_id: str,
    attachments: list[dict[str, Any]] | None = None,
    request_span: Span | None = None,
) -> Iterator[str]:
    """把事件序列编码成 SSE 文本帧（POST / GET 共用）。"""
    for event, data in iter_events(
        conversation_id=conversation_id,
        title=title,
        message=message,
        history=history,
        top_k=top_k,
        category=category,
        user_id=user_id,
        attachments=attachments,
        request_span=request_span,
    ):
        yield sse(event, data)


def stream_resume_events(
    *,
    conversation_id: int,
    approved: bool,
    user_id: str,
    request_span: Span | None = None,
) -> Iterator[str]:
    """把确认后的续跑事件编码成 SSE 文本帧。"""
    for event, data in iter_resume_events(
        conversation_id=conversation_id,
        approved=approved,
        user_id=user_id,
        request_span=request_span,
    ):
        yield sse(event, data)
