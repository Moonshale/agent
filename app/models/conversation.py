"""会话表。"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.chat_run import ChatRun
    from app.models.conversation_memory import ConversationMemory
    from app.models.message import Message


class Conversation(TimestampMixin, Base):
    __tablename__ = "conversations"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200), default="新会话")
    # 归属用户；接入登录前的老数据没有归属（NULL），登录后对任何用户都不可见
    user_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    # 子会话指向父会话；父会话被删时子会话一并删除
    parent_id: Mapped[int | None] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=True, index=True
    )

    messages: Mapped[list[Message]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="Message.id",
    )
    memory: Mapped[ConversationMemory | None] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        uselist=False,
    )
    runs: Mapped[list[ChatRun]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
    )
