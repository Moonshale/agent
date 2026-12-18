"""会话管理接口：所有读写都限定在当前登录用户自己的会话内。"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import CurrentUser, DbSession
from app.core.exceptions import NotFoundError
from app.models.chat_run import ChatRun
from app.models.conversation import Conversation
from app.schemas.conversation import (
    ConversationCreate,
    ConversationDetail,
    ConversationOut,
    ConversationUpdate,
)
from app.services.chat_runs import (
    ACTIVE_STATUSES,
    cancel_run,
    latest_active_run,
    run_to_schema,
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
) -> ConversationDetail:
    conversation = _owned(db, conversation_id, user.id)
    detail = ConversationDetail.model_validate(conversation)
    active = latest_active_run(db, conversation_id, user.id)
    if active is not None:
        detail.active_run = run_to_schema(active)
    return detail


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
    # 先取消进行中的后台任务，避免删除后 worker 仍在写事件
    active_runs = list(
        db.scalars(
            select(ChatRun).where(
                ChatRun.conversation_id == conversation_id,
                ChatRun.status.in_(ACTIVE_STATUSES),
            )
        ).all()
    )
    for run in active_runs:
        cancel_run(run_id=run.id, user_id=user.id)
    db.expire_all()
    db.delete(conversation)
    db.commit()
