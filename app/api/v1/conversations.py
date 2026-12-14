"""会话管理接口。"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Query
from sqlalchemy import select

from app.api.deps import DbSession
from app.core.exceptions import NotFoundError
from app.models.conversation import Conversation
from app.schemas.conversation import (
    ConversationCreate,
    ConversationDetail,
    ConversationOut,
    ConversationUpdate,
)

router = APIRouter()


@router.post("", response_model=ConversationOut, status_code=201)
def create_conversation(payload: ConversationCreate, db: DbSession) -> Conversation:
    if payload.parent_id is not None and db.get(Conversation, payload.parent_id) is None:
        raise NotFoundError("父会话不存在")

    conversation = Conversation(title=payload.title or "新会话", parent_id=payload.parent_id)
    db.add(conversation)
    db.commit()
    db.refresh(conversation)
    return conversation


@router.get("", response_model=list[ConversationOut])
def list_conversations(
    db: DbSession,
    limit: int = Query(default=50, ge=1, le=200),
) -> list[Conversation]:
    return list(
        db.scalars(
            select(Conversation).order_by(Conversation.updated_at.desc()).limit(limit)
        ).all()
    )


@router.get("/{conversation_id}", response_model=ConversationDetail)
def get_conversation(conversation_id: int, db: DbSession) -> Conversation:
    conversation = db.get(Conversation, conversation_id)
    if conversation is None:
        raise NotFoundError("会话不存在")
    return conversation


@router.patch("/{conversation_id}", response_model=ConversationOut)
def update_conversation(
    conversation_id: int, payload: ConversationUpdate, db: DbSession
) -> Conversation:
    conversation = db.get(Conversation, conversation_id)
    if conversation is None:
        raise NotFoundError("会话不存在")
    conversation.title = payload.title
    conversation.updated_at = datetime.now(UTC)
    db.commit()
    db.refresh(conversation)
    return conversation


@router.delete("/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: int, db: DbSession) -> None:
    conversation = db.get(Conversation, conversation_id)
    if conversation is None:
        raise NotFoundError("会话不存在")
    db.delete(conversation)
    db.commit()
