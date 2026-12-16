"""会话管理接口：所有读写都限定在当前登录用户自己的会话内。"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import CurrentUser, DbSession
from app.core.exceptions import NotFoundError
from app.models.conversation import Conversation
from app.schemas.conversation import (
    ConversationCreate,
    ConversationDetail,
    ConversationOut,
    ConversationUpdate,
)

router = APIRouter()


def _owned(db: Session, conversation_id: int, user_id: str) -> Conversation:
    """取当前用户的会话；不存在或属于别人都按「不存在」处理。"""
    conversation = db.get(Conversation, conversation_id)
    if conversation is None or conversation.user_id != user_id:
        raise NotFoundError("会话不存在")
    return conversation


@router.post("", response_model=ConversationOut, status_code=201)
def create_conversation(
    payload: ConversationCreate, db: DbSession, user: CurrentUser
) -> Conversation:
    if payload.parent_id is not None:
        _owned(db, payload.parent_id, user.id)

    conversation = Conversation(
        title=payload.title or "新会话",
        parent_id=payload.parent_id,
        user_id=user.id,
    )
    db.add(conversation)
    db.commit()
    db.refresh(conversation)
    return conversation


@router.get("", response_model=list[ConversationOut])
def list_conversations(
    db: DbSession,
    user: CurrentUser,
    limit: int = Query(default=50, ge=1, le=200),
) -> list[Conversation]:
    return list(
        db.scalars(
            select(Conversation)
            .where(Conversation.user_id == user.id)
            .order_by(Conversation.updated_at.desc())
            .limit(limit)
        ).all()
    )


@router.get("/{conversation_id}", response_model=ConversationDetail)
def get_conversation(
    conversation_id: int, db: DbSession, user: CurrentUser
) -> Conversation:
    return _owned(db, conversation_id, user.id)


@router.patch("/{conversation_id}", response_model=ConversationOut)
def update_conversation(
    conversation_id: int,
    payload: ConversationUpdate,
    db: DbSession,
    user: CurrentUser,
) -> Conversation:
    conversation = _owned(db, conversation_id, user.id)
    conversation.title = payload.title
    conversation.updated_at = datetime.now(UTC)
    db.commit()
    db.refresh(conversation)
    return conversation


@router.delete("/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: int, db: DbSession, user: CurrentUser) -> None:
    conversation = _owned(db, conversation_id, user.id)
    db.delete(conversation)
    db.commit()
