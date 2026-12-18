"""对话接口：检索 + 生成，并把消息落到会话里。所有接口都要求登录，且只能操作自己的会话。"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from opentelemetry import trace
from sqlalchemy.orm import Session

from app.api.deps import CurrentUser, DbSession
from app.core.exceptions import NotFoundError
from app.models.conversation import Conversation
from app.models.message import Message
from app.schemas.chat import (
    ChatRequest,
    ChatResponse,
    PendingConfirm,
    ResumeRequest,
    SourceItem,
)
from app.services.agent import answer_question, get_pending_interrupt
from app.services.chat_stream import (
    STREAM_HEADERS,
    stream_events,
    stream_resume_events,
    thread_id_for,
)
from app.services import attachments as attachment_service
from app.services.long_term_memory import inject_long_term_memory, schedule_extraction
from app.services.memory import build_history

router = APIRouter()


def _owned_conversation(db: Session, conversation_id: int, user_id: str) -> Conversation:
    conversation = db.get(Conversation, conversation_id)
    if conversation is None or conversation.user_id != user_id:
        raise NotFoundError("会话不存在")
    return conversation


def _prepare(
    payload: ChatRequest, db: Session, user_id: str
) -> tuple[int, str, list[dict[str, Any]], list[dict[str, Any]]]:
    """新建/校验会话、校验附件、按记忆模式取历史、落用户消息。

    返回 (会话 id, 标题, 历史消息, 本轮附件完整内容)。
    """
    # 先校验附件归属，避免无效请求创建会话/落消息
    owned = attachment_service.load_owned(db, payload.attachment_ids, user_id)
    snapshots = [attachment_service.snapshot(item) for item in owned]
    current_attachments = [attachment_service.materialize(item) for item in owned]

    if payload.conversation_id is None:
        conversation = Conversation(title=payload.message[:30], user_id=user_id)
        db.add(conversation)
        db.commit()
        db.refresh(conversation)
    else:
        conversation = _owned_conversation(db, payload.conversation_id, user_id)

    conversation_id = conversation.id
    title = conversation.title

    # 先取历史（不含本轮问题），再按设置里的记忆模式裁剪/压缩
    history = build_history(db, conversation_id, user_id=user_id)
    # 历史消息里带着附件快照，补齐文本/图片路径供模型理解之前上传的内容
    history = attachment_service.hydrate_history(db, history, user_id)
    # 长期记忆插在历史最前面，位于 Agent 系统提示之后、本轮问题之前
    history = inject_long_term_memory(db, history, payload.message, user_id=user_id)

    db.add(
        Message(
            conversation_id=conversation_id,
            role="user",
            content=payload.message,
            attachments=snapshots or None,
        )
    )
    conversation.updated_at = datetime.now(UTC)
    db.commit()

    return conversation_id, title, history, current_attachments


@router.post("/chat", response_model=ChatResponse)
def chat(payload: ChatRequest, db: DbSession, user: CurrentUser) -> ChatResponse:
    conversation_id, _, history, attachments = _prepare(payload, db, user.id)

    answer, sources = answer_question(
        payload.message,
        history=history,
        top_k=payload.top_k,
        category=payload.category,
        attachments=attachments,
    )

    conversation = db.get(Conversation, conversation_id)
    db.add(
        Message(
            conversation_id=conversation_id,
            role="assistant",
            content=answer,
            sources=sources or None,
        )
    )
    if conversation is not None:
        conversation.updated_at = datetime.now(UTC)
    db.commit()

    # 异步抽取长期记忆，不阻塞本次响应
    schedule_extraction(conversation_id, payload.message, answer, user_id=user.id)

    return ChatResponse(
        conversation_id=conversation_id,
        answer=answer,
        sources=[SourceItem(**item) for item in sources],
    )


@router.post("/chat/stream")
def chat_stream(
    payload: ChatRequest, db: DbSession, user: CurrentUser
) -> StreamingResponse:
    """SSE 流式问答（POST，请求体传参）。

    事件序列：``start``（会话信息）→ ``sources``（检索来源）→ 若干 ``delta``
    → ``done``（完整答案）；出错时发 ``error`` 并结束。GET 版本见 ``chat_get``。
    模型要调用工具时会先发 ``interrupt`` 并结束本轮流，等前端调
    ``POST /chat/resume`` 决定允许/拒绝后再继续。
    """
    conversation_id, title, history, attachments = _prepare(payload, db, user.id)

    return StreamingResponse(
        stream_events(
            conversation_id=conversation_id,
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


@router.post("/chat/resume")
def chat_resume(
    payload: ResumeRequest, db: DbSession, user: CurrentUser
) -> StreamingResponse:
    """人工确认后继续被 ``interrupt`` 暂停的那一轮（SSE）。

    拒绝时不会真的执行工具，模型会收到一条「用户拒绝执行」的工具消息后继续作答。
    事件序列与首轮相同，若模型再次请求确认会再发一条 ``interrupt``。
    """
    _owned_conversation(db, payload.conversation_id, user.id)

    return StreamingResponse(
        stream_resume_events(
            conversation_id=payload.conversation_id,
            approved=payload.approved,
            user_id=user.id,
            request_span=trace.get_current_span(),
        ),
        media_type="text/event-stream",
        headers=STREAM_HEADERS,
    )


@router.get("/chat/pending", response_model=PendingConfirm | None)
def chat_pending(
    conversation_id: int, db: DbSession, user: CurrentUser
) -> PendingConfirm | None:
    """该会话是否还停在人工确认上；刷新页面后前端用它回显确认卡片。

    挂起信息只存在检查点里（确认那一轮不落消息），所以需要单独查。
    """
    _owned_conversation(db, conversation_id, user.id)

    pending = get_pending_interrupt(thread_id_for(conversation_id))
    return PendingConfirm(**pending) if pending is not None else None
