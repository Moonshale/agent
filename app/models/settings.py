"""应用设置表：每个用户一行。"""

from __future__ import annotations

from sqlalchemy import Boolean, Float, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class AppSettings(TimestampMixin, Base):
    __tablename__ = "app_settings"

    id: Mapped[int] = mapped_column(primary_key=True)
    # 按用户隔离；NULL 是接入登录前的历史行
    user_id: Mapped[str | None] = mapped_column(String(36), nullable=True, unique=True, index=True)
    # 会话记忆模式：window / token / summary / summary_buffer
    memory_mode: Mapped[str] = mapped_column(String(32), default="window")
    # 滑动窗口保留的消息条数（window / summary_buffer 使用）
    memory_window_messages: Mapped[int] = mapped_column(Integer, default=10)
    # token 模式下的上下文预算
    memory_max_tokens: Mapped[int] = mapped_column(Integer, default=2000)
    # 长期记忆开关：开启后每轮结束异步抽取、提问时向量召回
    long_term_memory_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    # 每次提问最多注入多少条长期记忆
    memory_recall_top_k: Mapped[int] = mapped_column(Integer, default=5)
    # 召回相似度门槛（0-1）
    memory_min_score: Mapped[float] = mapped_column(Float, default=0.3)
