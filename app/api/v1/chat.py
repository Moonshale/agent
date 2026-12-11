"""对话接口：检索 + 生成，并把消息落到会话里。"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from app.api.deps import DbSession
from app.core.config import get_settings
from app.core.exceptions import NotFoundError
from app.models.conversation import Conversation
from app.models.message import Message
from app.schemas.chat import ChatRequest, ChatResponse, SourceItem
from app.services.agent import answer_question
from app.services.chat_stream import STREAM_HEADERS, stream_events

router = APIRouter()


def _prepare(payload: ChatRequest, db: DbSession) -> tuple[int, str, list[dict[str, str]]]:
    """新建/校验会话、取历史、落用户消息，返回 (会话 id, 标题, 历史消息)。"""
    settings = get_settings()

    if payload.conversation_id is None:
        conversation = Conversation(title=payload.message[:30])
        db.add(conversation)
        db.commit()
        db.refresh(conversation)
    else:
        conversation = db.get(Conversation, payload.conversation_id)
        if conversation is None:
            raise NotFoundError("会话不存在")

    conversation_id = conversation.id
    title = conversation.title

    # 先取历史（不含本轮问题），供多轮上下文使用
    rows = db.scalars(
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.id.desc())
        .limit(settings.max_context_messages)
    ).all()
    history = [{"role": message.role, "content": message.content} for message in reversed(rows)]

    db.add(Message(conversation_id=conversation_id, role="user", content=payload.message))
    conversation.updated_at = datetime.now(UTC)
    db.commit()

    return conversation_id, title, history


@router.post("/chat", response_model=ChatResponse)
def chat(payload: ChatRequest, db: DbSession) -> ChatResponse:
    conversation_id, _, history = _prepare(payload, db)

    answer, sources = answer_question(
        payload.message,
        history=history,
        top_k=payload.top_k,
        category=payload.category,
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

    return ChatResponse(
        conversation_id=conversation_id,
        answer=answer,
        sources=[SourceItem(**item) for item in sources],
    )


@router.post("/chat/stream")
def chat_stream(payload: ChatRequest, db: DbSession) -> StreamingResponse:
    """SSE 流式问答（POST，请求体传参）。

    事件序列：``start``（会话信息）→ ``sources``（检索来源）→ 若干 ``delta``
    → ``done``（完整答案）；出错时发 ``error`` 并结束。GET 版本见 ``chat_get``。
    """
    conversation_id, title, history = _prepare(payload, db)

    return StreamingResponse(
        stream_events(
            conversation_id=conversation_id,
            title=title,
            message=payload.message,
            history=history,
            top_k=payload.top_k,
            category=payload.category,
        ),
        media_type="text/event-stream",
        headers=STREAM_HEADERS,
    )
