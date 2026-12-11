"""应用设置表（单用户应用，固定一行 id=1）。"""

from __future__ import annotations

from sqlalchemy import Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin

SETTINGS_ID = 1


class AppSettings(TimestampMixin, Base):
    __tablename__ = "app_settings"

    id: Mapped[int] = mapped_column(primary_key=True)
    # 会话记忆模式：window / token / summary / summary_buffer
    memory_mode: Mapped[str] = mapped_column(String(32), default="window")
    # 滑动窗口保留的消息条数（window / summary_buffer 使用）
    memory_window_messages: Mapped[int] = mapped_column(Integer, default=10)
    # token 模式下的上下文预算
    memory_max_tokens: Mapped[int] = mapped_column(Integer, default=2000)
