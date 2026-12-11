"""会话记忆：保存历史消息的增量摘要，避免每次重算整段对话。"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.conversation import Conversation


class ConversationMemory(TimestampMixin, Base):
    __tablename__ = "conversation_memories"

    conversation_id: Mapped[int] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), primary_key=True
    )
    # 已压缩历史的摘要文本
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 摘要已经覆盖到的最后一条消息 id，只增量摘要新消息
    upto_message_id: Mapped[int | None] = mapped_column(Integer, nullable=True)

    conversation: Mapped[Conversation] = relationship(back_populates="memory", uselist=False)
