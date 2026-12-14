"""长期记忆表：跨会话保留用户的事实、偏好与结论。

与会话内的 ``ConversationMemory`` 互补：那边管「这一轮带多少历史」，
这里管「哪些信息换了会话也值得一直记得」。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin

DEFAULT_USER_ID = "default"

# 允许的记忆类型：事实 / 偏好 / 用户画像 / 已确认结论
MEMORY_KINDS = ("fact", "preference", "profile", "decision")


class UserMemory(TimestampMixin, Base):
    __tablename__ = "user_memories"

    id: Mapped[int] = mapped_column(primary_key=True)
    # 单用户应用先固定为 default，将来接入登录后按用户隔离
    user_id: Mapped[str] = mapped_column(String(64), default=DEFAULT_USER_ID, index=True)
    kind: Mapped[str] = mapped_column(String(32), default="fact")
    # 规范化后的一句话事实，直接拼进系统提示
    content: Mapped[str] = mapped_column(Text)
    # 向量用 JSON 存：测试库是 SQLite，pgvector 类型建表会失败；数据量大再迁 pgvector
    embedding: Mapped[list[float] | None] = mapped_column(JSON, nullable=True)
    importance: Mapped[int] = mapped_column(Integer, default=3)
    # active：参与召回；superseded：被更新的事实替代，保留以便追溯
    status: Mapped[str] = mapped_column(String(16), default="active", index=True)
    source_conversation_id: Mapped[int | None] = mapped_column(
        ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True
    )
    last_used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
