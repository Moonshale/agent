"""后台对话任务接口：创建 run、查询状态、事件续传、人工确认与取消。

生成过程跑在进程内后台线程，与 HTTP 连接解耦：客户端断开只结束事件订阅，
任务继续执行并落库；切回会话或刷新后按 ``active_run.last_seq`` 从断点续订。
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Iterator
from typing import Any

from fastapi import APIRouter, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from app.api.deps import CurrentUser, DbSession, resolve_user
from app.api.v1.chat import _owned_conversation, _prepare
from app.core.exceptions import ConflictError, NotFoundError
from app.db.session import get_session_factory
from app.models.chat_run import ChatRun, ChatRunEvent
from app.schemas.chat import ChatRequest, ChatRunOut, RunResumeRequest
from app.services.chat_runs import (
    TERMINAL_STATUSES,
    _manager,
    cancel_run,
    latest_active_run,
    run_to_schema,
    start_initial_run,
    start_resume_run,
)
from app.services.chat_stream import STREAM_HEADERS, sse

router = APIRouter()
logger = logging.getLogger(__name__)

# 单进程内串行化「检查活跃 run → 落用户消息 → 创建 run」，避免并发请求同时开两个 run
_start_guard = threading.Lock()


def _owned_run(db: DbSession, run_id: str, user_id: str) -> ChatRun:
    run = db.get(ChatRun, run_id)
    if run is None or run.user_id != user_id:
        raise NotFoundError("任务不存在")
    return run


def _resolve_token(request: Request, token: str | None) -> str | None:
    """优先查询参数 token（EventSource 不能带请求头），否则取 Authorization 头。"""
    if token:
        return token
    header = request.headers.get("authorization") or ""
    if header.lower().startswith("bearer "):
        return header[7:].strip() or None
    return None


@router.post("/chat/runs", response_model=ChatRunOut, status_code=201)
def create_chat_run(
    payload: ChatRequest, db: DbSession, user: CurrentUser
) -> ChatRunOut:
    """创建后台任务：落用户消息后立即返回，生成在后台线程继续。"""
    with _start_guard:
        if payload.conversation_id is not None:
            _owned_conversation(db, payload.conversation_id, user.id)
            if latest_active_run(db, payload.conversation_id, user.id) is not None:
                raise ConflictError("该会话正在生成中，请等待完成或先取消")
        conversation_id, title, history, attachments = _prepare(payload, db, user.id)
        run = start_initial_run(
            conversation_id=conversation_id,
            title=title,
            message=payload.message,
            history=history,
            top_k=payload.top_k,
            category=payload.category,
            user_id=user.id,
            attachments=attachments,
        )
        run_id = run.id

    fresh = db.get(ChatRun, run_id)
    return run_to_schema(fresh or run)


@router.get("/chat/runs/{run_id}", response_model=ChatRunOut)
def get_chat_run(run_id: str, db: DbSession, user: CurrentUser) -> ChatRunOut:
    return run_to_schema(_owned_run(db, run_id, user.id))


@router.post("/chat/runs/{run_id}/resume", response_model=ChatRunOut)
def resume_chat_run(
    run_id: str,
    payload: RunResumeRequest,
    db: DbSession,
    user: CurrentUser,
) -> ChatRunOut:
    """人工确认后继续同一个 run；前端按返回的 last_seq 续订后续事件。"""
    run = start_resume_run(run_id=run_id, approved=payload.approved, user_id=user.id)
    fresh = db.get(ChatRun, run.id)
    return run_to_schema(fresh or run)


@router.post("/chat/runs/{run_id}/cancel", response_model=ChatRunOut)
def cancel_chat_run(run_id: str, user: CurrentUser) -> ChatRunOut:
    return cancel_run(run_id=run_id, user_id=user.id)


def _load_run_events(
    run_id: str, after_seq: int
) -> tuple[list[tuple[int, str, dict[str, Any]]], str | None]:
    """读 run 状态与 seq > after_seq 的事件；先读状态再读事件，避免漏掉终止事件。"""
    with get_session_factory()() as session:
        status = session.scalar(select(ChatRun.status).where(ChatRun.id == run_id))
        rows = session.execute(
            select(ChatRunEvent.seq, ChatRunEvent.event, ChatRunEvent.data)
            .where(ChatRunEvent.run_id == run_id, ChatRunEvent.seq > after_seq)
            .order_by(ChatRunEvent.seq)
        ).all()
    events = [(int(row[0]), str(row[1]), row[2] or {}) for row in rows]
    return events, status


def _iter_run_sse(run_id: str, after_seq: int) -> Iterator[str]:
    """从 DB 回放 seq > after_seq 的事件，然后等待新事件直到任务终止或暂停确认。"""
    cursor = after_seq
    condition = _manager.condition(run_id)
    while True:
        with condition:
            events, status = _load_run_events(run_id, cursor)
            if events:
                heartbeat = False
            elif (
                status is None
                or status in TERMINAL_STATUSES
                or status == "waiting_confirm"
            ):
                return
            else:
                # 持有条件锁检查完再 wait，避免发布方在「检查」与「等待」之间 notify 丢失
                if condition.wait(timeout=15.0):
                    continue
                heartbeat = True

        if events:
            for seq, event, data in events:
                cursor = seq
                yield sse(event, {**data, "seq": seq})
            continue
        if heartbeat:
            # 长时间无事件时发 SSE 注释心跳，避免代理断开空闲连接
            yield ": ping\n\n"


@router.get("/chat/runs/{run_id}/events")
def stream_chat_run_events(
    run_id: str,
    request: Request,
    db: DbSession,
    token: str | None = Query(
        default=None, description="登录 token（EventSource 不能带请求头）"
    ),
    after_seq: int = Query(default=0, ge=0, description="只回放 seq 大于该值的事件"),
) -> StreamingResponse:
    """订阅任务事件（SSE）：先回放历史事件，再实时等待新事件；断开不会取消任务。"""
    user = resolve_user(db, _resolve_token(request, token))
    _owned_run(db, run_id, user.id)
    # 订阅期间用独立短会话查库，提前释放请求依赖的数据库连接
    db.close()
    return StreamingResponse(
        _iter_run_sse(run_id, after_seq),
        media_type="text/event-stream",
        headers=STREAM_HEADERS,
    )
