"""后台对话任务与事件表：支持切换会话/断线后的状态恢复与事件续传。"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.conversation import Conversation


class ChatRun(TimestampMixin, Base):
    __tablename__ = "chat_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    conversation_id: Mapped[int] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    # running | waiting_confirm | done | failed | cancelled
    status: Mapped[str] = mapped_column(String(16), default="running", index=True)
    # initial | resume
    phase: Mapped[str] = mapped_column(String(16), default="initial")
    partial_answer: Mapped[str] = mapped_column(Text, default="")
    sources: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    # 工具确认挂起载荷：{action, calls}
    pending: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 当前阶段进度提示（如“正在查询北京天气…”），正文增量恢复或结束时清空
    status_text: Mapped[str | None] = mapped_column(String(200), nullable=True)
    last_seq: Mapped[int] = mapped_column(Integer, default=0)

    conversation: Mapped["Conversation"] = relationship(back_populates="runs")
    events: Mapped[list["ChatRunEvent"]] = relationship(
        back_populates="run",
        cascade="all, delete-orphan",
        order_by="ChatRunEvent.seq",
    )


class ChatRunEvent(Base):
    __tablename__ = "chat_run_events"
    __table_args__ = (UniqueConstraint("run_id", "seq", name="uq_chat_run_events_run_seq"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[str] = mapped_column(
        ForeignKey("chat_runs.id", ondelete="CASCADE"), index=True
    )
    seq: Mapped[int] = mapped_column(Integer)
    event: Mapped[str] = mapped_column(String(32))
    data: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    run: Mapped["ChatRun"] = relationship(back_populates="events")
